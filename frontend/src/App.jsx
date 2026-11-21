import { useEffect, useMemo, useState } from "react";

const FISH_CHOICES = [
  { id: "ilish", name: "Hilsa (Ilish) · ইলিশ" },
  { id: "rupchanda", name: "Chinese pomfret · রূপচাঁদা" },
  { id: "poa", name: "Pama croaker · পোয়া" },
  { id: "chingri", name: "Tiger prawn · বাগদা চিংড়ি" },
  { id: "koral", name: "Barramundi · কোরাল" },
  { id: "loitta", name: "Bombay duck · লইট্টা" },
];

function makeConversationId() {
  return `customer-${globalThis.crypto?.randomUUID?.() ?? Date.now()}`;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Request failed (${response.status})`);
  }
  return data;
}

function App() {
  const [view, setView] = useState("customer");
  const [conversationId] = useState(makeConversationId);
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      text: "Hello! Ask me about our fish list, prices, or policies. I can also prepare a request for staff review.",
    },
  ]);
  const [message, setMessage] = useState("");
  const [fishId, setFishId] = useState("rupchanda");
  const [quantity, setQuantity] = useState("1");
  const [area, setArea] = useState("");
  const [showOrderForm, setShowOrderForm] = useState(false);
  const [reviews, setReviews] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [apiReady, setApiReady] = useState(false);

  const selectedFish = useMemo(
    () => FISH_CHOICES.find((fish) => fish.id === fishId),
    [fishId],
  );

  useEffect(() => {
    requestJson("/health")
      .then(() => setApiReady(true))
      .catch(() => setApiReady(false));
  }, []);

  useEffect(() => {
    if (view === "staff") loadReviews();
  }, [view]);

  async function loadReviews() {
    setError("");
    try {
      const data = await requestJson("/staff/reviews");
      setReviews(data);
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  async function sendChat(text = message) {
    const cleanText = text.trim();
    if (!cleanText || loading) return;
    setError("");
    setMessages((current) => [...current, { role: "customer", text: cleanText }]);
    setMessage("");
    setLoading(true);
    try {
      const result = await requestJson("/chat", {
        method: "POST",
        body: JSON.stringify({ conversation_id: conversationId, message: cleanText }),
      });
      setMessages((current) => [...current, { role: "assistant", ...result }]);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  async function prepareOrder(event) {
    event.preventDefault();
    if (!area.trim() || Number(quantity) <= 0 || loading) return;
    const orderMessage = `Please prepare a demo request for ${quantity} kg of ${selectedFish.name} in ${area.trim()}.`;
    setError("");
    setMessages((current) => [...current, { role: "customer", text: orderMessage }]);
    setShowOrderForm(false);
    setLoading(true);
    try {
      const result = await requestJson("/chat", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: conversationId,
          message: orderMessage,
          tool_requests: [
            {
              name: "prepare_order_request",
              arguments: {
                items: [{ fish_id: fishId, quantity_kg: Number(quantity) }],
                area: area.trim(),
                customer_note: "Customer request prepared through the demo form.",
              },
            },
          ],
        }),
      });
      setMessages((current) => [...current, { role: "assistant", ...result }]);
      setArea("");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  async function decideReview(conversation, decision) {
    setError("");
    try {
      const result = await requestJson(`/staff/review/${encodeURIComponent(conversation)}`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          staff_note: "Reviewed in the fictional classroom demo.",
        }),
      });
      setMessages((current) => current.map((item) =>
        item.conversation_id === conversation && item.status === "needs_staff_review"
          ? { ...item, status: "completed", decision, answer: result.answer }
          : item,
      ));
      await loadReviews();
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="#customer" onClick={() => setView("customer")}>
          <span className="brand-mark" aria-hidden="true">FF</span>
          <span><strong>Fish Fello</strong><small>Smart Order Assistant</small></span>
        </a>
        <div className="topbar-right">
          <span className={`api-indicator ${apiReady ? "online" : "offline"}`}>
            <i /> {apiReady ? "API connected" : "API not connected"}
          </span>
          <nav className="view-switch" aria-label="App view">
            <button className={view === "customer" ? "selected" : ""} onClick={() => setView("customer")}>Customer chat</button>
            <button className={view === "staff" ? "selected" : ""} onClick={() => setView("staff")}>Staff review</button>
          </nav>
        </div>
      </header>

      
      {error && <div className="error-banner" role="alert">{error}</div>}

      {view === "customer" ? (
        <section className="customer-layout">
          <aside className="intro-card">
            <div className="eyebrow">CUSTOMER ASSISTANT</div>
            <h1>What can we help you find?</h1>
            <p>Ask about fish and listed prices, check a synthetic order, or find information in our documents.</p>
            <div className="suggestion-list">
              <button onClick={() => sendChat("What fish are listed and what are their prices?")}>Show listed fish and prices <span>→</span></button>
              <button onClick={() => sendChat("What is the status of FF-DEMO-1001?")}>Check demo order FF-DEMO-1001 <span>→</span></button>
              <button onClick={() => sendChat("What does the demo say about freshness?")}>Ask about freshness <span>→</span></button>
            </div>
            <div className="conversation-tag">Conversation <code>{conversationId.slice(0, 19)}…</code></div>
          </aside>

          <section className="chat-card" aria-label="Customer chat">
            <div className="chat-heading"><div><strong>Fish Fello assistant</strong><span>Usually replies in a moment</span></div><span className="online-dot" /></div>
            <div className="messages" aria-live="polite">
              {messages.map((item, index) => (
                <article className={`message-row ${item.role}`} key={`${index}-${item.role}`}>
                  <div className="avatar">{item.role === "assistant" ? "FF" : "You"}</div>
                  <div className="message-content">
                    <div className="message-bubble">{item.text || item.answer}
                      {item.status === "needs_staff_review" && <span className="pending-label">Waiting for staff review · not confirmed</span>}
                      {item.status === "completed" && item.decision && <span className="pending-label">Staff {item.decision === "approve" ? "approved" : "rejected"} this demo request. No order was confirmed.</span>}
                    </div>
                    {item.citations?.length > 0 && <div className="citation-box"><strong>Sources</strong>{item.citations.map((citation, citationIndex) => <div key={citationIndex}><code>{citation.source_name}</code><p>{citation.quote}</p></div>)}</div>}
                  </div>
                </article>
              ))}
              {loading && <div className="typing-indicator">Assistant is working…</div>}
            </div>
            <form className="composer" onSubmit={(event) => { event.preventDefault(); sendChat(); }}>
              <input value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Ask about fish, price, or a demo order…" aria-label="Your message" />
              <button className="send-button" type="submit" disabled={loading || !message.trim()}>Send <span>↑</span></button>
            </form>
            <button className="order-toggle" onClick={() => setShowOrderForm((visible) => !visible)}>{showOrderForm ? "Close request form" : "+ Prepare an order request for staff"}</button>
            {showOrderForm && <form className="order-form" onSubmit={prepareOrder}>
              <div className="order-form-heading"><strong>Request staff review</strong><span>This prepares a request only. It does not confirm an order.</span></div>
              <label>Fish<select value={fishId} onChange={(event) => setFishId(event.target.value)}>{FISH_CHOICES.map((fish) => <option key={fish.id} value={fish.id}>{fish.name}</option>)}</select></label>
              <div className="form-row"><label>Quantity (kg)<input type="number" min="0.1" step="0.1" value={quantity} onChange={(event) => setQuantity(event.target.value)} required /></label><label>Delivery area<input value={area} onChange={(event) => setArea(event.target.value)} placeholder="Fictional area" required /></label></div>
              <button className="primary-button" type="submit" disabled={loading}>Send request for review</button>
            </form>}
          </section>
        </section>
      ) : (
        <section className="staff-layout">
          <div className="staff-heading"><div><div className="eyebrow">STAFF WORKSPACE</div><h1>Requests awaiting review</h1><p>Approve or reject a request. Approval does not confirm stock or delivery.</p></div><button className="refresh-button" onClick={loadReviews}>Refresh list ↻</button></div>
          {reviews.length === 0 ? <div className="empty-state"><div className="empty-icon">✓</div><h2>No pending requests</h2><p>Customer requests sent for review will appear here.</p></div> : <div className="review-list">{reviews.map((review) => <article className="review-card" key={review.conversation_id}>
            <div className="review-card-top"><div><span className="review-status">PENDING REVIEW</span><h2>Order request</h2></div><code>{review.conversation_id}</code></div>
            <div className="review-meta"><div><span>Area</span><strong>{review.request.area}</strong></div><div><span>Customer note</span><strong>{review.request.customer_note || "—"}</strong></div></div>
            <div className="review-items"><span>Requested fish</span>{review.request.items?.map((item, index) => { const fish = FISH_CHOICES.find((choice) => choice.id === item.fish_id); return <div key={index}><strong>{fish?.name || item.fish_id}</strong><span>{item.quantity_kg} kg</span></div>; })}</div>
            <div className="review-warning">Reviewing this demo request does not confirm the customer’s order or guarantee availability.</div>
            <div className="review-actions"><button className="reject-button" onClick={() => decideReview(review.conversation_id, "reject")}>Reject request</button><button className="approve-button" onClick={() => decideReview(review.conversation_id, "approve")}>Approve for follow-up</button></div>
          </article>)}</div>}
        </section>
      )}
      <footer className="footer"><span>Fish Fello Smart Order Assistant</span><span>Synthetic demo data only</span></footer>
    </main>
  );
}

export default App;
