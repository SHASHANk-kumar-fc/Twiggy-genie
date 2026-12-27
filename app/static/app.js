// All text goes in with textContent, never innerHTML, so nothing the AI or a
// restaurant writes can run as code.

const $ = (selector) => document.querySelector(selector);
const rupees = (n) => `₹${n.toLocaleString("en-IN")}`;
let token = localStorage.getItem("token");

function el(tag, options = {}, ...children) {
  const node = Object.assign(document.createElement(tag), options);
  node.append(...children.filter((c) => c != null));
  return node;
}

async function api(path, method = "GET", body) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  // Every press waits for the one before it, so one lost answer must not block the cart and Checkout for good.
  // Not for the order itself: it may have been placed, although the answer got lost.
  const signal = /^\/(cart|orders\/preview)/.test(path) ? AbortSignal.timeout(25000) : undefined;
  const reply = await fetch(`/api${path}`, { method, headers, body: body && JSON.stringify(body), signal }).catch(() => {
    throw new Error("I couldn't reach the server. Check your connection, and try again.");
  });
  if (reply.ok) return reply;
  const problem = await reply.json().catch(() => ({}));
  if (reply.status === 401 && path !== "/login") logOut();
  const detail = problem.detail?.[0];
  const error = new Error(
    problem.message || (detail ? `${detail.loc.at(-1)}: ${detail.msg}` : "Something went wrong. Try again."),
  );
  error.code = problem.error;
  throw error;
}
const json = async (...args) => (await api(...args)).json();

// Reads "data: {...}" lines as they arrive.
async function readEvents(reply, onEvent) {
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop();
    for (const event of events) onEvent(JSON.parse(event.slice(6)));
  }
}

// ---------- Account ----------

let signingUp = false;
let me = null;

const cityNames = [...$("#profile-template").content.querySelectorAll("[name=city] option")]
  .map((option) => option.value).filter(Boolean);
$("#cities").append(...cityNames.map((city) =>
  el("button", { type: "button", className: "quiet", textContent: city, onclick: () => chooseCity(city) })));

function chooseCity(city) {
  if (!signingUp) $("#switch-form").click();
  const select = $("#account-form [name=city]");
  select.value = city;
  select.dispatchEvent(new Event("change"));
  $("#account-form [name=email]").focus();
}

function markCity(city) {
  for (const b of $("#cities").children) b.setAttribute("aria-pressed", b.textContent === city);
}

function profileFields() {
  const fields = $("#profile-template").content.cloneNode(true);
  const button = fields.querySelector(".locate");
  button.onclick = () =>
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        const form = button.closest("form");
        form.dataset.lat = coords.latitude;
        form.dataset.lng = coords.longitude;
        button.textContent = "Location added";
      },
      () => { button.textContent = "Location not available. We'll use the city centre."; },
    );
  return fields;
}

function readProfile(form) {
  const data = Object.fromEntries(new FormData(form));
  data.allergens = data.allergens.split(",").map((a) => a.trim()).filter(Boolean);
  data.budget = data.budget ? Number(data.budget) : null;
  if (form.dataset.lat) {
    data.lat = Number(form.dataset.lat);
    data.lng = Number(form.dataset.lng);
  }
  return data;
}

$("#switch-form").onclick = () => {
  signingUp = !signingUp;
  $("#account-title").textContent = signingUp ? "Create your account" : "Log in";
  $("#account-form .main").textContent = signingUp ? "Create account" : "Log in";
  $("#switch-form").textContent = signingUp ? "Have an account? Log in" : "New here? Create an account";
  $("#account-form [name=password]").autocomplete = signingUp ? "new-password" : "current-password";
  $("#signup-fields").hidden = !signingUp;
  $("#signup-fields").replaceChildren();
  $("#account-form .error").textContent = "";
  markCity("");
  if (!signingUp) return;
  const again = el("input", {
    name: "again", type: "password", minLength: 8, autocomplete: "new-password", required: true,
  });
  $("#signup-fields").append(el("label", {}, "Password again ", again), profileFields());
  $("#signup-fields [name=city]").onchange = (event) => markCity(event.target.value);
};

// Shows the details that decide what we deliver and where, before the account is made.
function checkDetails(data) {
  const diets = Object.fromEntries(
    [...$("#account-form [name=diet]").options].map((o) => [o.value, o.textContent]));
  const rows = {
    "Deliver to": `${data.address}, ${data.city}`,
    Diet: diets[data.diet],
    Allergies: data.allergens.join(", ") || "None",
    Budget: data.budget ? `${rupees(data.budget)} for one order` : "No limit",
  };
  $("#check-list").replaceChildren(...Object.entries(rows).flatMap(([name, value]) =>
    [el("dt", { textContent: name }), el("dd", { textContent: value })]));
  const other = cityNames.find((c) => c !== data.city && data.address.toLowerCase().includes(c.toLowerCase()));
  if (other) {
    $("#check-list").append(el("dd", {
      className: "error", textContent: `Your address mentions ${other}, but you chose ${data.city}.`,
    }));
  }
  const dialog = $("#check-dialog");
  dialog.returnValue = "";
  $("#check-yes").onclick = () => dialog.close("yes");
  dialog.showModal();
  return new Promise((done) => {
    dialog.addEventListener("close", () => done(dialog.returnValue === "yes"), { once: true });
  });
}

async function submit(form, work) {
  const button = form.querySelector(".main");
  const error = form.querySelector(".error");
  error.textContent = "";
  button.disabled = true;
  try {
    await work();
  } catch (e) {
    error.textContent = e.message;
  }
  button.disabled = false;
}

$("#account-form").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  submit(form, async () => {
    const data = signingUp ? readProfile(form) : Object.fromEntries(new FormData(form));
    if (signingUp) {
      if (data.again !== data.password) throw new Error("The two passwords are different.");
      delete data.again;
      if (!(await checkDetails(data))) return;
    }
    const isNew = signingUp;
    ({ token } = await json(signingUp ? "/signup" : "/login", "POST", data));
    localStorage.setItem("token", token);
    if (signingUp) $("#switch-form").click();
    form.reset();
    delete form.dataset.lat;
    await start();
    bubble("genie", isNew
      ? `Your account is ready, ${me.name}. You're logged in.`
      : `You're logged in. Welcome back, ${me.name}!`);
  });
};

function logOut() {
  token = me = null;
  localStorage.removeItem("token");
  $("#app").hidden = $("#nav").hidden = true;
  $("#welcome").hidden = false;
}
$("#logout").onclick = async () => { await api("/logout", "POST").catch(() => {}); logOut(); };

function showPlace(profile) {
  me = profile;
  $("#place").textContent = `Delivering to ${me.city}`;
  $("#place").title = `${me.address}, ${me.city}`;
}

$("#open-profile").onclick = $("#place").onclick = async () => {
  showPlace(await json("/me"));
  $("#profile-fields").replaceChildren(profileFields());
  const form = $("#profile-form");
  for (const key of ["name", "address", "city", "diet", "budget"]) form.elements[key].value = me[key] ?? "";
  form.elements.allergens.value = me.allergens.join(", ").replaceAll("_", " ");
  showOthers();
  $("#profile-dialog").showModal();
};
// What the customer said in a chat about friends or family. Genie asks before it uses any of this.
function showOthers() {
  $("#others").hidden = !me.others?.length;
  $("#others ul").replaceChildren(...(me.others ?? []).map((person) => el("li", {},
    el("span", { textContent: `${person.who}: ${person.foods.join(", ").replaceAll("_", " ")}` }),
    el("button", {
      type: "button", className: "quiet", textContent: "Forget", ariaLabel: `Forget allergies of ${person.who}`,
      onclick: async () => {
        me = await json(`/me/others/${encodeURIComponent(person.who)}`, "DELETE");
        showOthers();
      },
    }))));
}
$("#profile-form").onsubmit = (event) => {
  event.preventDefault();
  submit(event.target, async () => {
    showPlace(await json("/me", "PUT", readProfile(event.target)));
    $("#profile-dialog").close();
    await refreshCart();
  });
};

$("#open-connect").onclick = () => {
  $("#mcp-url").textContent = `${location.origin}/mcp`;
  $("#connect-dialog").showModal();
};
$("#make-token").onclick = async () => {
  $("#mcp-token").textContent = (await json("/mcp-token", "POST")).token;
};
document.querySelectorAll(".close").forEach((b) => { b.onclick = () => b.closest("dialog").close(); });

// ---------- Cart and orders ----------

function lines(items, right, sums = true) {
  return el("ul", { className: "lines" }, ...items.map((item) =>
    el("li", {},
      el("div", {},
        el("div", { textContent: item.name }),
        el("div", { className: "soft", textContent: `${item.quantity} × ${rupees(item.price)}${sums ? ` = ${rupees(item.price * item.quantity)}` : ""}` }),
        item.blocked_because.length
          ? el("div", { className: "blocked", textContent: `Remove this: ${item.blocked_because.join(", ")}` })
          : null),
      right(item))));
}
const total = (amount) =>
  el("div", { className: "total" }, el("span", { textContent: "Total" }), el("span", { textContent: rupees(amount) }));

// The numbers change at once, and are saved a moment later. Waiting for the server after every click was
// slow, and quick clicks counted from an old number.
const MOST_IN_ORDER = 50;
const isFull = () => cartNow.items.reduce((sum, i) => sum + i.quantity, 0) >= MOST_IN_ORDER;
let cartNow = null;
const unsaved = new Map();
// What + and − did to a dish. If another dish is picked instead, it starts from the amount before that:
// "5 dosas" said in the chat is about the food, but four presses on + were about this dish only.
const byHand = new Map();
function changedByHand(dishId, from, to) {
  const last = byHand.get(dishId);
  byHand.set(dishId, { from: last?.to === from ? last.from : from, to });
}
function amountWithoutPresses({ dish_id: dishId, quantity }) {
  const last = byHand.get(dishId);
  return last?.to === quantity ? last.from : quantity; // not equal: the chat changed it since then
}
let saveTimer, saving = Promise.resolve(), waitingToSave = 0, newestCart = null;
let wantsCard = false; // a dish was pressed, so its order card is shown when everything is saved
const stillSaving = () => waitingToSave > 0 || unsaved.size > 0;

function changeQuantity(dishId, by) {
  const line = cartNow.items.find((i) => i.dish_id === dishId);
  if (!line || (by > 0 && isFull())) return;
  changedByHand(dishId, line.quantity, line.quantity + by);
  line.quantity = Math.max(0, line.quantity + by);
  line.line_total = line.quantity * line.price;
  cartNow.items = cartNow.items.filter((i) => i.quantity);
  cartNow.total = cartNow.items.reduce((sum, i) => sum + i.line_total, 0);
  unsaved.set(dishId, line.quantity);
  drawCart();
  lockPreview();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveCart, 350);
}

// What the customer pressed is on the screen at once. This saves it, one thing after the other, and only
// the last answer is shown: an older one would undo the next press for a moment.
function save(change) {
  waitingToSave += 1;
  saving = saving.then(async () => {
    try {
      newestCart = (await change()) ?? newestCart;
    } catch (e) {
      bubble("genie", e.message);
      newestCart = await json("/cart").catch(() => null) ?? newestCart;
    }
    waitingToSave -= 1;
    if (stillSaving()) return;
    if (newestCart) showCart(newestCart);
    newestCart = null;
    if (wantsCard && cartNow.items.length) await newCard();
    else await renewPreview();
  }).catch((e) => bubble("genie", e.message));
  return saving;
}

// What + and − changed. The chat, Checkout and "Add" in a menu wait for this and for everything before it.
function saveCart() {
  clearTimeout(saveTimer);
  if (!unsaved.size) return saving;
  const changes = [...unsaved];
  unsaved.clear();
  return save(async () => {
    let cart;
    for (const [dishId, quantity] of changes) cart = await json("/cart/items", "PUT", { dish_id: dishId, quantity });
    return cart;
  });
}

function showCart(cart) {
  if (stillSaving()) return; // the last press shows the result
  cartNow = cart;
  for (const [id, { to }] of byHand) { // ordered, emptied, or changed in the chat
    if (cart.items.find((i) => i.dish_id === id)?.quantity !== to) byHand.delete(id);
  }
  drawCart();
}

function drawCart() {
  const cart = cartNow;
  const box = $("#cart");
  const pressed = box.contains(document.activeElement) ? document.activeElement.ariaLabel : null;
  if (!cart.items.length) {
    box.replaceChildren(el("p", { className: "soft", textContent: "Empty. Ask Genie for something to eat." }));
  } else {
    const change = (item, by, label, text) => el("button", {
      type: "button", textContent: text, ariaLabel: `${label} ${item.name}`,
      disabled: by > 0 && isFull(), onclick: () => changeQuantity(item.dish_id, by),
    });
    box.replaceChildren(
      el("p", { className: "soft", textContent: `${cart.restaurant_name}, about ${cart.eta_minutes} minutes` }),
      lines(cart.items, (item) => el("div", { className: "quantity" },
        change(item, -1, "One less", "−"), String(item.quantity), change(item, 1, "One more", "+"))),
      total(cart.total),
      el("div", { className: "row" },
        el("button", { type: "button", className: "main checkout", textContent: "Checkout", onclick: checkout }),
        el("button", { type: "button", className: "quiet", textContent: "Empty cart", onclick: emptyCart })),
    );
  }
  const limits = [
    ...cart.extra_diets.filter((diet) => diet !== "nonveg"), ...cart.extra_allergens.map((a) => `no ${a.replace("_", " ")}`),
    cart.max_total ? `up to ${rupees(cart.max_total)}` : null,
  ].filter(Boolean);
  if (limits.length) {
    box.append(el("p", { className: "soft", textContent: `Limits you gave Genie: ${limits.join(", ")}.` }));
    for (const name of cart.extra_allergens) {
      const label = `Remove "no ${name.replace("_", " ")}"`;
      box.append(el("button", { type: "button", className: "quiet", textContent: label, onclick: (e) => askFirst(e.target, () => removeAllergy(name)) }));
    }
    if (!cart.items.length) {
      box.append(el("button", { type: "button", className: "quiet", textContent: "Clear these limits", onclick: (e) => (cart.extra_allergens.length ? askFirst(e.target, clearLimits) : clearLimits()) }));
    }
  }
  if (pressed) [...box.querySelectorAll("button")].find((b) => b.ariaLabel === pressed)?.focus();
  markCheckout();
  markOptions();
}

// A dish can be picked from the list again after it was taken out of the cart.
function markOptions() {
  const inCart = new Set(cartNow.items.map((i) => i.dish_id));
  document.querySelectorAll(".option").forEach((b) => {
    b.disabled = inCart.has(b.dataset.dish);
    const does = b.querySelector(".does");
    does.textContent = !inCart.size ? "" : inCart.has(b.dataset.dish) ? "In your cart"
      : inCart.has(b.closest(".options").dataset.swaps) ? "Swaps the dish in your cart"
        : b.dataset.place === cartNow.restaurant_name ? "+ Adds to your order"
          : b === asking ? `Not added yet. Press again to empty your cart (${cartNow.restaurant_name}) and start with this dish`
            : "Another restaurant: can't be in the same order";
    does.classList.toggle("asks", b === asking && inCart.size > 0 && !b.disabled);
    does.classList.toggle("other", does.textContent.startsWith("Another"));
  });
}
const refreshCart = async () => showCart(await json("/cart"));

function emptyCart() {
  clearTimeout(saveTimer);
  unsaved.clear();
  byHand.clear();
  wantsCard = false;
  cartNow = { ...cartNow, items: [], total: 0, restaurant_name: null };
  drawCart();
  renewPreview();
  return save(() => json("/cart", "DELETE"));
}

// One list protects everyone, so the first click says what is lost.
function askFirst(button, remove) {
  button.textContent = "Remove it? Then nobody who eats is protected from it. Yes, remove";
  button.onclick = remove;
}

async function removeAllergy(name) {
  showCart(await json(`/cart/allergies/${encodeURIComponent(name)}`, "DELETE"));
}

// Emptying the cart keeps allergies said in chat. This removes all of them.
async function clearLimits() {
  showCart(await json("/cart?clear_allergies=true", "DELETE"));
}

// Only one order can be open. A preview that was never ordered goes away when another one takes its place,
// or it would look like a second order. What was ordered stays in the chat.
function stopOldPreviews() {
  document.querySelectorAll(".preview:not(.ordered)").forEach((card) => card.remove());
  livePreview = null;
  markCheckout();
}

function keepAsOrdered(orderId) {
  if (livePreview) livePreview.dataset.order = orderId;
  livePreview?.classList.add("ordered");
  livePreview?.querySelector(".row")?.replaceWith(el("div", { className: "status", textContent: "Ordered" }));
  livePreview = null;
  markCheckout();
}

const cartText = (items) => items.map((i) => `${i.dish_id} ${i.quantity}`).sort().join();

// The preview that can still be ordered always shows what is in the cart now.
let livePreview = null;

function lockPreview() {
  const button = livePreview?.querySelector(".row button");
  if (button) { button.disabled = true; button.textContent = "Updating…"; }
}

async function renewPreview() {
  const card = livePreview;
  if (!card?.isConnected) return; // none, or it was in another chat
  if (!cartNow.items.length) {
    livePreview = null;
    card.remove();
    return;
  }
  try {
    const preview = await json(`/orders/preview?chat_id=${chatId}&renewed=true`, "POST");
    if (livePreview === card && !stillSaving()) showPreview(preview, card);
  } catch (e) {
    if (livePreview === card && !stillSaving()) showCannotOrder(e.message, card);
  }
}

// The card stays, and says what is in the way. It gets its button back as soon as that is solved.
function showCannotOrder(why, oldCard) {
  putPreview(el("div", { className: "card preview" },
    el("h2", { textContent: cartNow.restaurant_name }),
    lines(cartNow.items, (item) => el("strong", { textContent: rupees(item.price * item.quantity) }), false),
    total(cartNow.total),
    el("p", { className: "error", textContent: why })), cartNow.items, oldCard);
}

function putPreview(card, items, oldCard) {
  if (oldCard) livePreview = null; // it is replaced in the same place
  else stopOldPreviews();
  if (oldCard?.isConnected) oldCard.replaceWith(card);
  else add(card);
  livePreview = card;
  card.dataset.cart = cartText(items);
  markCheckout();
}

// Dishes from a search. A dish from the restaurant in the cart is added to it. One order comes from one
// restaurant, so a dish from another one takes its place.
let asking = null, askedAt = 0; // the dish from another restaurant that was pressed once, and when
const OVER_BUDGET = "Above your usual budget";

function showOptions({ options, based_on: basedOn, first, total, replaces, asked }, currentId, firstIsInPreview) {
  let swapping = Boolean(replaces); // "swap the paneer for something else": only the next pick
  const buttons = options.map((dish, i) => {
    const facts = [
      dish.restaurant_name, `${dish.eta_minutes} min`, `spice ${dish.spice_level}/5`];
    const button = el("button", { type: "button", className: "option" },
      el("span", {}, el("strong", { textContent: `${first + i}. ${dish.name}` }),
        el("span", { className: "soft", textContent: facts.join(", ") }),
        el("span", { className: "soft" }, ...filteredRatings(dish.rating, dish.restaurant_rating)),
        dish.your_taste ? el("span", { className: "taste", textContent: dish.your_taste }) : null,
        dish.over_usual_budget ? el("span", { className: "over", textContent: OVER_BUDGET }) : null,
        el("span", { className: "does" })),
      el("span", { textContent: rupees(dish.price) }));
    button.dataset.dish = dish.dish_id;
    button.dataset.place = dish.restaurant_name;
    return button;
  });
  const pick = (dish, button) => {
    const { items, restaurant_name: place } = cartNow;
    const old = items.find((i) => i.dish_id === currentId);
    const same = place === dish.restaurant_name;
    const adding = items.length > 0 && same && !(swapping && old);
    // Without asking, we only take out the dish that they said to swap. A double-click isn't a second yes.
    const agreed = asking === button && Date.now() - askedAt > 700;
    const replaceCart = agreed || (swapping && items.length === 1 && Boolean(old));
    if (items.length && !same && !replaceCart) {
      if (asking !== button) askedAt = Date.now();
      asking = button;
      markOptions();
      return;
    }
    if (isFull() && adding) {
      bubble("genie", `One order can hold at most ${MOST_IN_ORDER} dishes.`);
      return;
    }
    const quantity = adding ? (asked ? dish.quantity : 1) : old ? amountWithoutPresses(old) : dish.quantity;
    const goesOut = !adding && old ? old.dish_id : null;
    const line = { dish_id: dish.dish_id, name: dish.name, price: dish.price, quantity, line_total: dish.price * quantity, blocked_because: [] };
    const stay = same ? items.filter((i) => i.dish_id !== goesOut) : [];
    cartNow = {
      ...cartNow, items: [...stay, line], restaurant_name: dish.restaurant_name,
      eta_minutes: Math.max(dish.eta_minutes, ...(stay.length ? [cartNow.eta_minutes] : [])),
    };
    cartNow.total = cartNow.items.reduce((sum, i) => sum + i.line_total, 0);
    asking = null;
    currentId = dish.dish_id;
    swapping = false;
    delete card.dataset.swaps;
    wantsCard = true;
    drawCart();
    lockPreview();
    save(async () => {
      let cart;
      try {
        cart = await json("/cart/items", "PUT", { dish_id: dish.dish_id, quantity, replace_cart: replaceCart });
      } catch (e) {
        if (e.code !== "DIFFERENT_RESTAURANT") throw e;
        asking = button; // the cart was changed somewhere else, such as in a second tab
        askedAt = Date.now();
        wantsCard = false;
        return json("/cart");
      }
      if (same && goesOut) cart = await json("/cart/items", "PUT", { dish_id: goesOut, quantity: 0 });
      return cart;
    });
  };
  buttons.forEach((b, i) => { b.onclick = () => pick(options[i], b); });
  const title = firstIsInPreview ? `Other dishes that fit you (${options.length} of ${total})` : swapping ? "Pick one to swap in" : asked && options[0].quantity > 1 ? `Pick one (${options[0].quantity} of it)` : "Pick one";
  const card = add(el("div", { className: "card options" },
    el("h2", { textContent: title }),
    options.length > 5 ? el("p", { className: "soft", textContent: `${options.length} dishes here, scroll down in this list to see them all.` }) : null,
    basedOn.length ? el("p", { className: "soft", textContent: `Based on: ${basedOn.join(", ")}` }) : null,
    el("div", { className: options.length > 5 ? "list long" : "list" }, ...buttons)));
  if (swapping) card.dataset.swaps = currentId;
  if (cartNow) markOptions();
  if (first > 1) card.scrollIntoView({ block: "start" }); // a long list is read from its first dish
}

// Checkout shows the order card in the chat. After that the same button orders, so the order can be finished
// here on the right too. It always does what the button on the card would do, and nothing else.
let checkoutChanged = 0; // when it got another meaning, so a double-click on Checkout can't order
function orderButton() {
  const button = livePreview?.isConnected ? livePreview.querySelector(".row .main") : null;
  return button && livePreview.dataset.cart === cartText(cartNow.items) ? button : null;
}

function markCheckout() {
  const button = $("#cart .checkout");
  if (!button || button.textContent === "Opening…") return;
  const order = orderButton();
  const text = order ? order.textContent : "Checkout";
  if (button.textContent !== text) checkoutChanged = Date.now();
  button.textContent = text;
  button.disabled = Boolean(order?.disabled);
}

function lookAtCard() {
  const card = livePreview;
  if (!card?.isConnected) return;
  card.scrollIntoView({ block: "nearest" });
  card.querySelector(".row")?.scrollIntoView({ block: "nearest" });
  card.classList.add("look");
  setTimeout(() => card.classList.remove("look"), 2500);
}

function isInView(node) {
  const { top, bottom } = node.getBoundingClientRect(), box = $("#messages").getBoundingClientRect();
  return top >= box.top - 2 && bottom <= box.bottom + 2;
}

async function checkout(event) {
  const order = orderButton();
  if (order && event.currentTarget.textContent === order.textContent) {
    if (Date.now() - checkoutChanged < 700) return;
    if (!isInView(order)) lookAtCard(); // what is ordered must be on the screen first
    else if (!stillSaving()) order.click();
    return;
  }
  const button = event.currentTarget;
  button.disabled = true;
  button.textContent = "Opening…";
  try {
    await saveCart();
    await newCard();
  } finally {
    button.textContent = ""; // for markCheckout, if the cart wasn't drawn again
    markCheckout();
  }
  lookAtCard();
}

async function newCard() {
  try {
    const preview = await json(`/orders/preview?chat_id=${chatId}`, "POST");
    chatId = preview.chat_id;
    if (stillSaving()) return; // something was pressed since then, and its answer brings the card
    wantsCard = false;
    showPreview(preview);
  } catch (e) {
    if (stillSaving()) return;
    wantsCard = false;
    if (cartNow?.items.length) showCannotOrder(e.message);
    else bubble("genie", e.message);
  }
}

function showPreview(preview, oldCard) {
  const confirm = el("button", { type: "button", className: "main", textContent: `Place order for ${rupees(preview.total)}` });
  let secondYes = false;
  confirm.onclick = async () => {
    if (stillSaving()) return; // its button is locked too
    confirm.disabled = true;
    markCheckout();
    try {
      const reply = await json("/orders", "POST", {
        confirmation_id: preview.confirmation_id, second_yes: secondYes,
      });
      if (reply.result === "needs_second_yes") {
        secondYes = true;
        confirm.textContent = "Yes, I'm sure. Place it";
        confirm.disabled = false;
        markCheckout();
        bubble("genie", `${reply.message.split(" Nothing was ordered.")[0]} Are you sure?`);
        return;
      }
      keepAsOrdered(reply.order.order_id);
      document.querySelectorAll(".options").forEach((card) => card.remove());
      bubble("genie", `Done! Your order from ${reply.order.restaurant_name} is placed.`);
      follow(reply.order);
    } catch (e) {
      bubble("genie", e.message);
      stopOldPreviews();
    }
    await refreshCart();
  };
  const card = el("div", { className: "card preview" },
    el("h2", { textContent: preview.restaurant_name }),
    lines(preview.items, (item) => el("strong", { textContent: rupees(item.price * item.quantity) }), false),
    total(preview.total),
    el("p", { className: "soft", textContent: `To ${preview.delivery_address}, in about ${preview.eta_minutes} minutes` }),
    preview.avoiding.length
      ? el("p", { className: "soft", textContent: `Avoiding: ${preview.avoiding.join(", ").replaceAll("_", " ")}.` })
      : null,
    ...[...preview.warnings, ...preview.needs_second_yes].map((text) => el("p", { className: "error", textContent: text })),
    preview.cannot_check.length
      ? el("p", { className: "error", textContent: `We can't check these allergies: ${preview.cannot_check.join(", ")}. Ask the restaurant.` })
      : null,
    el("p", { className: "soft", textContent: preview.cancel_policy }),
    el("div", { className: "row" }, confirm));
  putPreview(card, preview.items, oldCard);
}

const STATUS = {
  PLACED: "Order placed", ACCEPTED: "Restaurant accepted", PREPARING: "Being prepared",
  OUT_FOR_DELIVERY: "Out for delivery", DELIVERED: "Delivered", CANCELLED: "Cancelled",
};

function removeFinishedOrders() {
  document.querySelectorAll("#orders .finished").forEach((card) => card.remove());
}

async function follow(order) {
  const status = el("div");
  const cancel = el("button", { type: "button", className: "quiet", textContent: "Cancel order" });
  const card = el("div", { className: "order" },
    el("div", { textContent: order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ") }),
    el("div", { className: "soft", textContent: `${order.restaurant_name}, ${rupees(order.total)}` }),
    status, cancel);
  removeFinishedOrders(); // they are under "Orders"
  $("#orders").prepend(card);
  let last, sure = false;
  const show = (now) => {
    status.className = `status ${now.status}`;
    status.textContent = STATUS[now.status];
    if (["DELIVERED", "CANCELLED"].includes(now.status)) card.classList.add("finished");
    if (now.status === "CANCELLED") {
      const ordered = document.querySelector(`.preview[data-order="${now.order_id}"] .status`); // it said "Ordered"
      if (ordered) Object.assign(ordered, { textContent: "Cancelled", className: "status CANCELLED" });
      setTimeout(() => card.remove(), 8000);
      status.textContent = `Cancelled, ${rupees(now.cancel_fee_charged)} charged`;
    }
    cancel.hidden = !now.can_cancel;
    if (last && last !== now.status) bubble("genie", `${STATUS[now.status]}: ${now.restaurant_name}`);
    last = now.status;
  };
  show(order);
  cancel.onclick = async () => {
    // The first click shows what it costs, the second one cancels.
    if (!sure) {
      sure = true;
      cancel.textContent = `Yes, cancel. I still pay ${rupees(order.total)}`;
      return;
    }
    try {
      show(await json(`/orders/${order.order_id}/cancel`, "POST"));
    } catch (e) {
      bubble("genie", e.message);
    }
  };
  if (!["DELIVERED", "CANCELLED"].includes(order.status)) {
    await readEvents(await api(`/orders/${order.order_id}/events`), show).catch(() => {});
  }
}

const when = (time) => new Date(time).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

$("#open-orders").onclick = async () => {
  const orders = await json("/orders");
  $("#order-list").replaceChildren(...orders.map((order) => el("li", {},
    el("div", {},
      el("strong", { textContent: order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ") }),
      el("div", { className: "soft", textContent: `${order.restaurant_name}, ${when(order.placed_at)}` }),
      el("div", { className: `status ${order.status}`, textContent: STATUS[order.status] })),
    el("span", { textContent: rupees(order.total) }))));
  if (!orders.length) $("#order-list").append(el("li", { className: "soft", textContent: "No orders yet." }));
  $("#orders-dialog").showModal();
};

// ---------- Browse ----------

const browse = $("#browse-dialog");
const browseError = (text) => { browse.querySelector(".error").textContent = text; };

// Every row has two ratings. The one that was filtered on is ticked, so a 4.9 dish from a 3.5 restaurant
// doesn't look like a mistake.
const filterValue = (name) => Number($("#browse-form").elements[name].value) || 0;
const screenFilters = () => Object.fromEntries(["min_rating", "min_restaurant_rating", "max_price", "price_level", "sort_by"].map((name) => (
  [name, name.startsWith("m") ? filterValue(name) : $("#browse-form").elements[name].value])));

// The filters count in the chat too, so the chat always says that they are on.
function showFilters() {
  const { min_rating: dish, min_restaurant_rating: place, max_price: price, price_level: level, sort_by: order } = screenFilters();
  const on = [dish ? `dishes ★ ${dish}+` : null, place ? `restaurants ★ ${place}+` : null, price ? `up to ${rupees(price)}` : null, level || null,
    { rating: "best rated dishes first", restaurant_rating: "best rated restaurants first", price: "cheapest first", eta: "fastest first" }[order] ?? null].filter(Boolean);
  $("#filters-on").hidden = !on.length;
  $("#filters-on span").textContent = `Filters on: ${on.join(", ")}`;
}

function filteredRatings(dish, restaurant) {
  const part = (stars, of, field) => (filterValue(field)
    ? el("strong", { textContent: `✓ ★ ${stars} ${of}` }) : el("span", { textContent: `★ ${stars} ${of}` }));
  return [part(dish, "dish", "min_rating"), ", ", part(restaurant, "restaurant", "min_restaurant_rating")];
}

const priceBand = (place) => "₹".repeat(place.price_band);

function dishRow(dish, place, showPlace = true) {
  const button = el("button", {
    type: "button", className: "quiet", textContent: "Add", ariaLabel: `Add ${dish.name}`, disabled: !dish.allowed,
  });
  let replace = false;
  button.onclick = async () => {
    browseError("");
    button.disabled = true;
    const label = button.textContent;
    button.textContent = "Adding…"; // the server may be slow to answer
    try {
      await saveCart();
      const inCart = cartNow.items.find((i) => i.dish_id === dish.dish_id);
      const quantity = (inCart?.quantity ?? 0) + 1;
      if (inCart) changedByHand(dish.dish_id, inCart.quantity, quantity);
      showCart(await json("/cart/items", "PUT", { dish_id: dish.dish_id, quantity, replace_cart: replace }));
      replace = false;
      button.textContent = `${quantity} in cart, add 1 more`;
      await renewPreview();
    } catch (e) {
      if (e.code === "DIFFERENT_RESTAURANT") {
        replace = true;
        button.textContent = "Replace my cart";
        browseError("Your cart has food from another restaurant. One order comes from one restaurant.");
      } else {
        button.textContent = label;
        browseError(e.message);
      }
    }
    button.disabled = false;
  };
  const facts = [
    showPlace ? place.name : null, rupees(dish.price), `${dish.eta_minutes} min`, `spice ${dish.spice_level}/5`];
  return el("li", {},
    el("div", {},
      el("strong", { textContent: dish.name }),
      el("div", { className: "soft", textContent: facts.filter(Boolean).join(", ") }),
      el("div", { className: "soft" }, ...(showPlace ? filteredRatings(dish.rating, place.rating) : [`★ ${dish.rating}`])),
      dish.your_taste ? el("div", { className: "taste", textContent: dish.your_taste }) : null,
      dish.over_usual_budget ? el("div", { className: "over", textContent: OVER_BUDGET }) : null,
      dish.allowed ? null : el("div", { className: "blocked", textContent: `Not for you: ${dish.blocked_because.join(", ")}` })),
    button);
}

async function showMenu(place, whole = false) {
  browseError("");
  const { dishes: all } = await json(`/restaurants/${place.restaurant_id}/menu`);
  const rating = whole ? 0 : filterValue("min_rating"), price = whole ? 0 : filterValue("max_price");
  const dishes = all.filter((d) => d.rating >= rating && (!price || d.price <= price));
  const kept = [rating ? `rated ${rating} or more` : null, price ? `up to ${rupees(price)}` : null].filter(Boolean).join(", ");
  dishes.sort((a, b) => b.allowed - a.allowed || b.rating - a.rating);
  $("#browse-search").hidden = true;
  $("#browse-list").replaceChildren(
    el("li", {},
      el("div", {},
        el("h2", { textContent: place.name }),
        el("div", { className: "soft", textContent: `★ ${place.rating}, ${priceBand(place)}, ${place.cuisine}` }),
        kept ? el("div", { className: "soft", textContent: `${dishes.length} of ${all.length} dishes: ${kept}.` }) : null,
        kept ? el("button", { type: "button", className: "link", textContent: "Show the whole menu", onclick: () => showMenu(place, true).catch((e) => browseError(e.message)) }) : null),
      el("button", { type: "button", className: "quiet", textContent: "Back", onclick: () => runBrowse() })),
    ...dishes.map((dish) => dishRow(dish, place, false)));
  $("#browse-list").scrollTop = 0;
}

let browseCount = 0;
async function runBrowse(everyDish = false) {
  const mine = ++browseCount;
  const { show, ...filters } = Object.fromEntries(new FormData($("#browse-form")));
  filters.max_price ||= 0;
  browseError("");
  $("#browse-search").hidden = false;
  const note = $("#browse-note"), list = $("#browse-list");
  note.textContent = "Searching…";
  showFilters();
  list.classList.add("old"); // still the answer to the filters before
  try {
    const found = await json(`/restaurants?${new URLSearchParams({ ...filters, limit: 20, every_dish: everyDish })}`);
    if (mine !== browseCount) return; // a newer search has started
    const places = found.restaurants;
    let rows;
    if (show === "restaurants") {
      rows = places.map((place) => el("li", {},
        el("div", {},
          el("strong", { textContent: place.name }),
          el("div", { className: "soft", textContent: `★ ${place.rating}, ${priceBand(place)}, ${place.cuisine}` }),
          el("div", { className: "soft", textContent: `For you: ${place.dishes.map((d) => d.name).join(", ")}` })),
        el("button", {
          type: "button", className: "quiet", textContent: "Menu", ariaLabel: `Menu of ${place.name}`,
          onclick: () => showMenu(place).catch((e) => browseError(e.message)),
        })));
    } else {
      const dishes = places.flatMap((place) => place.dishes.map((dish) => ({ dish, place })));
      const by = {
        best: (a, b) => a.dish.rank - b.dish.rank, restaurant_rating: (a, b) => a.dish.rank - b.dish.rank,
        rating: (a, b) => b.dish.rating - a.dish.rating, price: (a, b) => a.dish.price - b.dish.price,
        eta: (a, b) => a.dish.eta_minutes - b.dish.eta_minutes,
      }[filters.sort_by];
      const overLast = (a, b) => a.dish.over_usual_budget - b.dish.over_usual_budget;
      dishes.sort((a, b) => overLast(a, b) || by(a, b));
      rows = dishes.map(({ dish, place }) => dishRow(dish, place));
    }
    const count = show === "restaurants" ? `${rows.length} restaurant${rows.length === 1 ? "" : "s"}`
      : rows.length < found.dishes_found ? `The best ${rows.length} of ${found.dishes_found} dishes, up to 3 from each restaurant`
        : `${rows.length} dish${rows.length === 1 ? "" : "es"}`;
    const only = [
      filterValue("min_rating") ? `Dishes rated ${filterValue("min_rating")} or more` : null,
      filterValue("min_restaurant_rating") ? `restaurants rated ${filterValue("min_restaurant_rating")} or more` : null,
    ].filter(Boolean).join(", ");
    note.textContent = [only ? `${only[0].toUpperCase()}${only.slice(1)}.` : "", `${count}.`, found.based_on.length ? `Only what fits you: ${found.based_on.join(", ")}.` : ""].filter(Boolean).join(" ");
    list.replaceChildren(...rows);
    if (show !== "restaurants" && rows.length < found.dishes_found) {
      const all = el("button", { type: "button", className: "link", textContent: `Show all ${found.dishes_found} dishes`, onclick: () => runBrowse(true) });
      list.append(el("li", {}, all));
    }
    if (!rows.length) {
      const why = Object.entries(found.dishes_hidden).map(([reason, n]) => `${n}: ${reason}`).join("; ");
      $("#browse-list").append(el("li", {
        className: "soft", textContent: `Nothing matches. ${why ? `Left out: ${why}.` : "Take away a filter, or press Clear."}` }));
    }
    list.scrollTop = 0;
  } catch (e) {
    if (mine !== browseCount) return;
    note.textContent = "";
    browseError(e.message);
  }
  if (mine === browseCount) list.classList.remove("old");
}
$("#open-browse").onclick = () => { browse.showModal(); runBrowse(); };
// A menu applies at once. What is typed waits for Apply or Enter.
$("#browse-form").onchange = (event) => { if (event.target.matches("select, [type=radio]")) runBrowse(); };
$("#filters-on button").onclick = () => $("#browse-form").reset();
$("#browse-form").onreset = () => setTimeout(runBrowse); // after the browser has emptied the fields
$("#browse-form").onsubmit = async (event) => {
  event.preventDefault();
  await runBrowse();
  if (innerWidth < 600) $("#browse-note").scrollIntoView(); // on a phone the filters fill the screen
};

// ---------- Chat ----------

let chatId = "new";

// A friend's allergy belongs to one chat, so the cart and the menu have to know which one is open.
async function useChat(id) {
  chatId = id;
  showCart(await json(`/chats/${id}/open`, "POST"));
}

function newChat() {
  if (busy) return;
  useChat("new").catch((e) => bubble("genie", e.message));
  welcome();
  $("#chat-input").focus();
}
$("#new-chat").onclick = newChat;

$("#open-chats").onclick = async () => {
  const list = $("#chat-list");
  const empty = () => list.children.length
    || list.append(el("li", { className: "soft", textContent: "No past chats yet." }));
  list.replaceChildren(...(await json("/chats")).map((chat) => {
    const row = el("li", {},
      el("button", { type: "button", className: "past", onclick: () => openChat(chat.chat_id) },
        el("strong", { textContent: chat.title }),
        el("span", { className: "soft", textContent: when(chat.updated_at) })),
      el("button", {
        type: "button", className: "quiet", textContent: "Delete", ariaLabel: `Delete chat: ${chat.title}`,
        onclick: async () => {
          await api(`/chats/${chat.chat_id}`, "DELETE");
          row.remove();
          empty();
          if (chatId === chat.chat_id) newChat();
        },
      }));
    return row;
  }));
  empty();
  $("#chats-dialog").showModal();
};

async function openChat(id) {
  if (busy) return;
  const past = await json(`/chats/${id}`);
  await useChat(id);
  $("#messages").replaceChildren();
  for (const message of past) bubble(message.role === "user" ? "user" : "genie", message.text.trim());
  $("#chats-dialog").close();
}

const TOOL_WORDS = {
  search_restaurants: "Searched restaurants", get_menu: "Opened a menu", add_to_cart: "Changed the cart",
  view_cart: "Looked at the cart", preview_order: "Prepared a preview", place_order: "Placed the order",
  track_order: "Checked the order", cancel_order: "Cancelled the order",
};

function add(node) {
  const box = $("#messages");
  box.append(node);
  box.scrollTop = box.scrollHeight;
  return node;
}

function setText(node, text) {
  // **bold** is the only formatting we show.
  node.replaceChildren(...text.split("**").map((part, i) => (i % 2 ? el("strong", { textContent: part }) : part)));
  $("#messages").scrollTop = $("#messages").scrollHeight;
}

function bubble(who, text) {
  const node = add(el("div", { className: `bubble ${who}` }));
  setText(node, text);
  return node;
}

const sweetsIn = {};
async function sellsSweets() {
  const { city } = me;
  sweetsIn[city] ??= json("/restaurants?query=dessert&max_price=200&limit=1").then((r) => r.dishes_found > 0, () => false);
  return sweetsIn[city];
}

function welcome() {
  $("#messages").replaceChildren();
  bubble("genie", "Hi! Tell me what you feel like eating. You can write in Hinglish too.");
  const examples = add(el("div", { className: "examples" }));
  // Half of the cities sell no dessert, and an example should work.
  sellsSweets().then((sweets) => {
    const ideas = ["Something spicy under ₹300 in 30 minutes", sweets ? "Kuch meetha khana hai, 200 ke andar" : "Kuch halka khana hai, 200 ke andar", "What was my last order?"];
    examples.replaceChildren(...ideas.map((text) =>
      el("button", { type: "button", className: "quiet", textContent: text, onclick: () => send(text) })));
  });
}

let busy = false;
async function send(text) {
  if (busy || !text) return;
  busy = true;
  $("#chat-form .main").disabled = true;
  $("#messages .examples")?.remove();
  bubble("user", text);
  removeFinishedOrders();
  await saveCart();

  let steps, trace, answer, shown, said = "";
  const waiting = add(el("div", { className: "trace", textContent: "Genie is thinking…" }));
  try {
    await readEvents(await api("/chat", "POST", { message: text, chat_id: chatId, filters: screenFilters() }), (event) => {
      if (event.type === "chat") chatId = event.chat_id;
      if (event.type === "tool") {
        if (!trace) {
          steps = el("ol");
          trace = add(el("details", { className: "trace" }, el("summary"), steps));
        }
        const details = Object.entries(event.args).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ");
        steps.append(el("li", {
          className: event.ok ? "" : "failed",
          textContent: `${TOOL_WORDS[event.name] ?? event.name}${event.ok ? "" : ` (${event.message})`}${details ? ` [${details}]` : ""}`,
        }));
        const count = steps.children.length;
        trace.firstChild.textContent = `${TOOL_WORDS[event.name] ?? event.name} · ${count} step${count > 1 ? "s" : ""}`;
        answer = null;
        said = "";
        add(waiting);
      } else if (event.type === "left_out") {
        add(waiting);
        waiting.textContent = event.text;
      } else if (event.type === "waiting") {
        add(waiting); // it may be gone after the first words
        waiting.textContent = `One moment, a lot of people are asking right now (about ${event.seconds} seconds)`;
      } else if (event.type === "text") {
        waiting.remove();
        answer ??= bubble("genie", "");
        said += event.text;
        setText(answer, said.trimStart());
      } else if (event.type === "preview") {
        showPreview(event.preview);
        refreshCart().catch(() => {});
        shown = event.preview;
        answer = null;
        said = "";
      } else if (event.type === "options") {
        showOptions(event, event.replaces ?? shown?.items[0].dish_id, Boolean(shown));
        answer = null; // what Genie says next belongs under the dishes
        said = "";
      } else if (event.type === "order") {
        keepAsOrdered(event.order.order_id);
        document.querySelectorAll(".options").forEach((card) => card.remove());
        follow(event.order);
      }
    });
  } catch (e) {
    bubble("genie", e.message);
  }
  waiting.remove();
  busy = false;
  $("#chat-form .main").disabled = false;
  if (token) {
    await refreshCart().catch(() => {});
    // The AI may have changed the cart without showing a new preview.
    if (livePreview && livePreview.dataset.cart !== cartText(cartNow.items)) await renewPreview();
    $("#chat-input").focus();
  }
}

$("#chat-form").onsubmit = (event) => {
  event.preventDefault();
  const input = $("#chat-input");
  const text = input.value.trim();
  if (busy) return;
  input.value = "";
  send(text);
};

// ---------- Start ----------

async function start() {
  const [profile, orders] = await Promise.all([json("/me"), json("/orders")]);
  showPlace(profile);
  $("#welcome").hidden = true;
  $("#app").hidden = $("#nav").hidden = false;
  $("#orders").replaceChildren();
  await useChat("new");
  welcome();
  // Only orders on their way. The others are under "Orders".
  orders.filter((o) => !["DELIVERED", "CANCELLED"].includes(o.status)).reverse().forEach(follow);
  $("#messages").scrollTop = $("#messages").scrollHeight;
}

if (token) {
  start().catch((e) => {
    // An expired login is handled in api(). Anything else keeps the login for the next try.
    $("#welcome").hidden = false;
    $("#account-form .error").textContent = token ? `${e.message} Reload the page to try again.` : "";
  });
} else {
  logOut();
}
