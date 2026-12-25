from tests.data import DISHES, RESTAURANTS, find


def dishes(result):
    return [d for r in result["restaurants"] for d in r["dishes"]]


def test_filters_are_respected(new_user):
    user = new_user(diet="veg", allergens=["peanut"])
    result = user(
        "search_restaurants", max_price=300, max_eta_minutes=30, spice="spicy", limit=20
    )
    assert dishes(result)
    for r in result["restaurants"]:
        assert r["is_open"] and r["city"] == "Bengaluru"
    for d in dishes(result):
        assert d["price"] <= 300 and d["eta_minutes"] <= 30 and d["spice_level"] >= 4
        assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]


def test_everyday_words_find_dishes(new_user):
    user = new_user(city="Mumbai")
    found = dishes(user("search_restaurants", query="chicken biryanis"))
    assert found and all("Chicken Biryani" in d["name"] for d in found)
    user = new_user(city="Bengaluru")
    assert user("search_restaurants", query="chinese food")["dishes_found"] > 0
    assert user("search_restaurants", query="dessert")["dishes_found"] > 0


def test_search_says_why_dishes_are_hidden(new_user):
    result = new_user(city="Chennai", allergens=["shellfish"])(
        "search_restaurants", query="prawn curry"
    )
    assert result["restaurants"] == []
    assert result["dishes_hidden"]["contains shellfish"] > 0


def test_menu_marks_blocked_dishes(new_user):
    menu = new_user(allergens=["dairy"])("get_menu", restaurant_id="R001")
    assert len(menu["dishes"]) == 25
    for d in menu["dishes"]:
        assert d["allowed"] == ("dairy" not in d["allergens"])


def test_quantity_is_the_final_amount(new_user):
    user = new_user()
    assert user("add_to_cart", dish_id="D0001", quantity=2)["total"] == 686
    # The same call again, as after a lost reply, changes nothing.
    assert user("add_to_cart", dish_id="D0001", quantity=2)["total"] == 686
    assert user("add_to_cart", dish_id="D0001", quantity=0)["items"] == []
    assert user.error("add_to_cart", dish_id="D0001", quantity=18000) == "BAD_QUANTITY"
    assert user.error("add_to_cart", dish_id="D0001", quantity=-1) == "BAD_QUANTITY"


def test_total_is_the_sum_of_the_lines(new_user):
    user = new_user()
    user("add_to_cart", dish_id="D0001", quantity=3)
    cart = user("add_to_cart", dish_id="D0002", quantity=2)
    assert cart["total"] == sum(i["price"] * i["quantity"] for i in cart["items"])


def test_closed_restaurant_is_refused(new_user):
    closed = find(is_open=False, city="Bengaluru")
    assert new_user().error("add_to_cart", dish_id=closed["id"]) == "RESTAURANT_CLOSED"


def test_one_restaurant_per_cart(new_user):
    user = new_user()
    user("add_to_cart", dish_id="D0001", quantity=1)
    other = find(skip=("R001",))
    assert user.error("add_to_cart", dish_id=other["id"]) == "DIFFERENT_RESTAURANT"
    cart = user("add_to_cart", dish_id=other["id"], replace_cart=True)
    assert [i["dish_id"] for i in cart["items"]] == [other["id"]]


def test_website_and_mcp_share_one_cart(client, new_user):
    user = new_user()
    user("add_to_cart", dish_id="D0001", quantity=1)
    client.put("/api/cart/items", json={"dish_id": "D0001", "quantity": 4}, headers=user.headers)
    assert user("view_cart")["items"][0]["quantity"] == 4


def all_dishes(result):
    return [(place["cuisine"], dish) for place in result["restaurants"] for dish in place["dishes"]]


def test_dishes_above_the_usual_budget_come_last_and_are_marked(new_user):
    user = new_user(budget=300, diet="veg")
    found = user("search_restaurants", query="dosa", limit=20)
    dishes = sorted((d for _, d in all_dishes(found)), key=lambda d: d["rank"])
    over = [d["price"] > 300 for d in dishes]
    assert True in over and False in over and over == sorted(over)
    assert [d["over_usual_budget"] for d in dishes] == over
    assert "your usual ₹300 budget" in found["based_on"]


def test_based_on_never_claims_an_allergen_we_cannot_check(new_user):
    found = new_user(allergens=["fish", "peanut"])("search_restaurants")
    assert "no peanut" in found["based_on"] and "no fish" not in found["based_on"]
    assert found["cannot_check"] == ["fish"]


def test_limit_said_in_chat_replaces_the_usual_budget(new_user):
    found = new_user(budget=150)("search_restaurants", max_total=300, sort_by="rating")
    assert all(d["price"] <= 300 for _, d in all_dishes(found))
    assert max(d["price"] for _, d in all_dishes(found)) > 150
    assert found["dishes_hidden"]["costs more than the ₹300 limit"] > 0


def order_dish(user, dish_id):
    user("add_to_cart", dish_id=dish_id, quantity=1)
    return user("place_order", confirmation_id=user("preview_order")["confirmation_id"])["order"]


def share_of(cuisine, result):
    top = sorted(all_dishes(result), key=lambda m: m[1]["rank"])[:5]
    return sum(c == cuisine for c, _ in top)


def test_past_orders_change_the_ranking_step_by_step(new_user):
    user = new_user()
    before = user("search_restaurants", limit=20)
    assert "your past orders" not in before["based_on"]
    cuisine = min({c for c, _ in all_dishes(before)}, key=lambda c: share_of(c, before))
    dish = next(d for c, d in all_dishes(before) if c == cuisine)
    for _ in range(6):
        order_dish(user, dish["dish_id"])
    after = user("search_restaurants", limit=20)
    assert share_of(cuisine, after) > share_of(cuisine, before)
    liked = next(d for c, d in all_dishes(after) if c == cuisine)
    assert liked["your_taste"] == f"You have ordered {cuisine} before"


def test_cancelled_orders_teach_nothing(new_user):
    user = new_user()
    user("cancel_order", order_id=order_dish(user, "D0001")["order_id"])
    assert "your past orders" not in user("search_restaurants")["based_on"]


def test_taste_never_beats_an_allergy(new_user):
    user = new_user()
    dish = find(has="dairy")
    user("add_to_cart", dish_id=dish["id"], quantity=1)
    user("place_order", confirmation_id=user("preview_order")["confirmation_id"])
    found = user("search_restaurants", extra_allergens=["dairy"], limit=20)
    assert all("dairy" not in d["allergens"] for _, d in all_dishes(found))


def test_dish_and_restaurant_ratings_are_separate_filters(client, new_user):
    user = new_user()
    dishes = user("search_restaurants", min_rating=4.5, limit=20)
    assert all(d["rating"] >= 4.5 for _, d in all_dishes(dishes))
    assert any(r["rating"] < 4.5 for r in dishes["restaurants"])
    places = user("search_restaurants", min_restaurant_rating=4.5, limit=20)["restaurants"]
    assert places and all(r["rating"] >= 4.5 for r in places)
    web = client.get("/api/restaurants?min_restaurant_rating=4.5&limit=20", headers=user.headers)
    assert [r["name"] for r in web.json()["restaurants"]] == [r["name"] for r in places]


def test_best_restaurants_still_follow_diet_allergies_and_budget(new_user):
    user = new_user(diet="veg", allergens=["dairy"], budget=250)
    found = user("search_restaurants", sort_by="restaurant_rating", limit=20)
    # Restaurants with something inside the budget come first, best rated on top.
    order = [(r["dishes"][0]["over_usual_budget"], -r["rating"]) for r in found["restaurants"]]
    assert len(order) > 1 and order == sorted(order)
    for _, dish in all_dishes(found):
        assert dish["veg_type"] == "veg" and "dairy" not in dish["allergens"]
        assert dish["over_usual_budget"] == (dish["price"] > 250)


def test_dish_price_is_hard_and_price_band_is_soft(new_user):
    user = new_user()
    dosas = [d["price"] for _, d in all_dishes(user("search_restaurants", query="dosa", limit=20))]
    dear = user("search_restaurants", query="dosa", price_level="expensive", limit=20)
    cheap = user("search_restaurants", query="dosa", price_level="cheap", limit=20)
    # Hard: every "expensive" dosa costs at least as much as every "cheap" one.
    lowest_dear = min(d["price"] for _, d in all_dishes(dear))
    assert lowest_dear >= max(d["price"] for _, d in all_dishes(cheap)) > min(dosas)
    # Soft: other bands are still there, only lower down.
    bands = [r["price_band"] for r in dear["restaurants"]]
    assert bands[0] == 3 and len(set(bands)) > 1


def test_a_named_price_always_wins_over_a_price_level(new_user):
    found = new_user()("search_restaurants", price_level="expensive", max_price=200, min_price=150)
    assert found["restaurants"]
    assert all(150 <= d["price"] <= 200 for _, d in all_dishes(found))


def test_expensive_goes_above_the_usual_budget_but_not_a_chat_limit_or_allergy(new_user):
    user = new_user(budget=150, allergens=["dairy"])
    found = user("search_restaurants", price_level="expensive", limit=20)
    assert max(d["price"] for _, d in all_dishes(found)) > 150
    assert all("dairy" not in d["allergens"] for _, d in all_dishes(found))
    limited = user("search_restaurants", price_level="expensive", max_total=300, limit=20)
    assert all(d["price"] <= 300 for _, d in all_dishes(limited))


def test_a_dish_name_never_falls_back_to_a_restaurant_name(new_user):
    """Bengaluru has a restaurant called Dosa Junction that sells desserts."""
    found = new_user(diet="veg", allergens=["peanut"])("search_restaurants", query="dosa", max_price=100)
    assert found["restaurants"] == []
