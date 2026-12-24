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
  const reply = await fetch(`/api${path}`, { method, headers, body: body && JSON.stringify(body) });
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
  $("#signup-fields").replaceChildren(...(signingUp ? [profileFields()] : []));
};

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
    ({ token } = await json(signingUp ? "/signup" : "/login", "POST", data));
    localStorage.setItem("token", token);
    form.reset();
    await start();
  });
};

function logOut() {
  token = null;
  localStorage.removeItem("token");
  $("#app").hidden = $("#nav").hidden = true;
  $("#welcome").hidden = false;
}
$("#logout").onclick = async () => { await api("/logout", "POST").catch(() => {}); logOut(); };

$("#open-profile").onclick = async () => {
  const me = await json("/me");
  $("#profile-fields").replaceChildren(profileFields());
  const form = $("#profile-form");
  for (const key of ["name", "address", "city", "diet", "budget"]) form.elements[key].value = me[key] ?? "";
  form.elements.allergens.value = me.allergens.join(", ").replaceAll("_", " ");
  $("#profile-dialog").showModal();
};
$("#profile-form").onsubmit = (event) => {
  event.preventDefault();
  submit(event.target, async () => {
    await api("/me", "PUT", readProfile(event.target));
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

function lines(items, right) {
  return el("ul", { className: "lines" }, ...items.map((item) =>
    el("li", {},
      el("div", {},
        el("div", { textContent: item.name }),
        el("div", { className: "soft", textContent: `${rupees(item.price)} each` }),
        item.blocked_because.length
          ? el("div", { className: "blocked", textContent: `Remove this: ${item.blocked_because.join(", ")}` })
          : null),
      right(item))));
}
const total = (amount) =>
  el("div", { className: "total" }, el("span", { textContent: "Total" }), el("span", { textContent: rupees(amount) }));

async function setQuantity(item, quantity) {
  try {
    showCart(await json("/cart/items", "PUT", { dish_id: item.dish_id, quantity }));
  } catch (e) {
    bubble("genie", e.message);
  }
}

function showCart(cart) {
  const box = $("#cart");
  if (!cart.items.length) {
    box.replaceChildren(el("p", { className: "soft", textContent: "Empty. Ask Genie for something to eat." }));
  } else {
    const change = (item, by, label, text) => el("button", {
      type: "button", textContent: text, ariaLabel: `${label} ${item.name}`,
      onclick: () => setQuantity(item, item.quantity + by),
    });
    box.replaceChildren(
      el("p", { className: "soft", textContent: `${cart.restaurant_name}, about ${cart.eta_minutes} minutes` }),
      lines(cart.items, (item) => el("div", { className: "quantity" },
        change(item, -1, "One less", "−"), String(item.quantity), change(item, 1, "One more", "+"))),
      total(cart.total),
      el("div", { className: "row" },
        el("button", { type: "button", className: "main", textContent: "Review order", onclick: reviewOrder }),
        el("button", { type: "button", className: "quiet", textContent: "Start over", onclick: startOver })),
    );
  }
  const limits = [
    ...cart.extra_diets, ...cart.extra_allergens.map((a) => `no ${a.replace("_", " ")}`),
    cart.max_total ? `up to ${rupees(cart.max_total)}` : null,
  ].filter(Boolean);
  if (limits.length) {
    box.append(el("p", { className: "soft", textContent: `Also following from this chat: ${limits.join(", ")}.` }));
    if (!cart.items.length) {
      box.append(el("button", { type: "button", className: "quiet", textContent: "Start over", onclick: startOver }));
    }
  }
}
const refreshCart = async () => showCart(await json("/cart"));

async function startOver() {
  showCart(await json("/cart", "DELETE"));
  await api("/chat", "DELETE");
  welcome();
}

async function reviewOrder() {
  try {
    showPreview(await json("/orders/preview", "POST"));
  } catch (e) {
    bubble("genie", e.message);
  }
}

function showPreview(preview) {
  document.querySelectorAll(".preview .row").forEach((row) => row.remove());
  const confirm = el("button", { type: "button", className: "main", textContent: `Place order for ${rupees(preview.total)}` });
  let secondYes = false;
  confirm.onclick = async () => {
    confirm.disabled = true;
    try {
      const reply = await json("/orders", "POST", {
        confirmation_id: preview.confirmation_id, second_yes: secondYes,
      });
      if (reply.result === "needs_second_yes") {
        secondYes = true;
        confirm.textContent = "Yes, I'm sure. Place it";
        confirm.disabled = false;
        bubble("genie", `${reply.message.split(" Nothing was ordered.")[0]} Are you sure?`);
        return;
      }
      confirm.parentElement.remove();
      bubble("genie", `Done! Your order from ${reply.order.restaurant_name} is placed.`);
      follow(reply.order);
    } catch (e) {
      bubble("genie", e.message);
      confirm.parentElement.remove();
    }
    await refreshCart();
  };
  add(el("div", { className: "card preview" },
    el("h2", { textContent: preview.restaurant_name }),
    lines(preview.items, (item) => el("span", { textContent: `${item.quantity} × ${rupees(item.price)}` })),
    total(preview.total),
    el("p", { className: "soft", textContent: `To ${preview.delivery_address}, in about ${preview.eta_minutes} minutes` }),
    preview.cannot_check.length
      ? el("p", { className: "error", textContent: `We can't check these allergies: ${preview.cannot_check.join(", ")}. Ask the restaurant.` })
      : null,
    el("div", { className: "row" }, confirm)));
}

const STATUS = {
  PLACED: "Order placed", ACCEPTED: "Restaurant accepted", PREPARING: "Being prepared",
  OUT_FOR_DELIVERY: "Out for delivery", DELIVERED: "Delivered", CANCELLED: "Cancelled",
};

async function follow(order) {
  const status = el("div");
  const cancel = el("button", { type: "button", className: "quiet", textContent: "Cancel order" });
  const card = el("div", { className: "order" },
    el("div", { textContent: order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ") }),
    el("div", { className: "soft", textContent: `${order.restaurant_name}, ${rupees(order.total)}` }),
    status, cancel);
  $("#orders").prepend(card);
  let last;
  const show = (now) => {
    status.className = `status ${now.status}`;
    status.textContent = STATUS[now.status];
    cancel.hidden = !["PLACED", "ACCEPTED"].includes(now.status);
    if (last && last !== now.status) bubble("genie", `${STATUS[now.status]}: ${now.restaurant_name}`);
    last = now.status;
  };
  show(order);
  cancel.onclick = async () => {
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

// ---------- Chat ----------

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

function welcome() {
  $("#messages").replaceChildren();
  bubble("genie", "Hi! Tell me what you feel like eating. You can write in Hinglish too.");
  const ideas = ["Something spicy under ₹300 in 30 minutes", "Kuch meetha khana hai, 200 ke andar", "What was my last order?"];
  add(el("div", { className: "examples" }, ...ideas.map((text) =>
    el("button", { type: "button", className: "quiet", textContent: text, onclick: () => send(text) }))));
}

let busy = false;
async function send(text) {
  if (busy || !text) return;
  busy = true;
  $("#chat-form .main").disabled = true;
  $("#messages .examples")?.remove();
  bubble("user", text);

  let steps, trace, answer, said = "";
  const waiting = add(el("div", { className: "trace", textContent: "Genie is thinking…" }));
  try {
    await readEvents(await api("/chat", "POST", { message: text }), (event) => {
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
      } else if (event.type === "text") {
        waiting.remove();
        answer ??= bubble("genie", "");
        said += event.text;
        setText(answer, said.trimStart());
      } else if (event.type === "preview") {
        showPreview(event.preview);
        answer = null;
        said = "";
      } else if (event.type === "order") {
        document.querySelectorAll(".preview .row").forEach((row) => row.remove());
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
  const [cart, orders, past] = await Promise.all([json("/cart"), json("/orders"), json("/chat")]);
  $("#welcome").hidden = true;
  $("#app").hidden = $("#nav").hidden = false;
  showCart(cart);
  $("#orders").replaceChildren();
  welcome();
  if (past.length) $("#messages .examples")?.remove();
  for (const message of past) bubble(message.role === "user" ? "user" : "genie", message.text.trim());
  orders.slice(0, 3).reverse().forEach(follow);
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
