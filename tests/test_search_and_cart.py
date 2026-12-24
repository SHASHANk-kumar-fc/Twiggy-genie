from tests.data import find


def dishes(result):
    return [d for r in result["restaurants"] for d in r["dishes"]]


def test_filters_are_respected(new_user):
    user = new_user(diet="veg", allergens=["peanut"])
    result = user(
        "search_restaurants", max_price=300, max_eta_minutes=30, min_spice=4, limit=20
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
