import { useEffect, useMemo, useState } from "react";

const FISH_CHOICES = [
  { id: "ilish", name: "ইলিশ" },
  { id: "rupchanda", name: "রূপচাঁদা" },
  { id: "poa", name: "পোয়া" },
  { id: "chingri", name: "বাগদা চিংড়ি" },
  { id: "koral", name: "কোরাল" },
  { id: "loitta", name: "লইট্টা" },
];

function makeConversationId() {
  return `আলাপ-${globalThis.crypto?.randomUUID?.() ?? Date.now()}`;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error("অনুরোধটি সম্পন্ন করা যায়নি। আবার চেষ্টা করুন।");
  }
  return data;
}

function App() {
  const [view, setView] = useState("customer");
  const [conversationId] = useState(makeConversationId);
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      text: "হ্যালো! কীভাবে সাহায্য করতে পারি? মাছ, দাম, ডেলিভারি বা অর্ডার সম্পর্কে জানতে লিখুন।",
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
      setError("সাময়িক সমস্যা হয়েছে। অনুগ্রহ করে আবার চেষ্টা করুন।");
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
      setError("সাময়িক সমস্যা হয়েছে। অনুগ্রহ করে আবার চেষ্টা করুন।");
    } finally {
      setLoading(false);
    }
  }

  async function prepareOrder(event) {
    event.preventDefault();
    if (!area.trim() || Number(quantity) <= 0 || loading) return;
    const orderMessage = `${selectedFish.name} ${quantity} কেজি ${area.trim()} এলাকায় ডেলিভারির জন্য অনুরোধ করছি।`;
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
                customer_note: "ওয়েবসাইটের অনুরোধ ফর্ম থেকে পাঠানো হয়েছে।",
              },
            },
          ],
        }),
      });
      setMessages((current) => [...current, { role: "assistant", ...result }]);
      setArea("");
    } catch (requestError) {
      setError("সাময়িক সমস্যা হয়েছে। অনুগ্রহ করে আবার চেষ্টা করুন।");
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
          staff_note: "ওয়েবসাইট থেকে পর্যালোচনা করা হয়েছে।",
        }),
      });
      setMessages((current) => current.map((item) =>
        item.conversation_id === conversation && item.status === "needs_staff_review"
          ? { ...item, status: "completed", decision, answer: result.answer }
          : item,
      ));
      await loadReviews();
    } catch (requestError) {
      setError("সাময়িক সমস্যা হয়েছে। অনুগ্রহ করে আবার চেষ্টা করুন।");
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="#customer" onClick={() => setView("customer")}>
          <span className="brand-mark" aria-hidden="true">মাছ</span>
          <span><strong>ফিশ ফেলো</strong><small>স্মার্ট অর্ডার সহকারী</small></span>
        </a>
        <div className="topbar-right">
          <span className={`api-indicator ${apiReady ? "online" : "offline"}`}>
            <i /> {apiReady ? "সংযোগ চালু" : "সংযোগ নেই"}
          </span>
          <nav className="view-switch" aria-label="অ্যাপের বিভাগ">
            <button className={view === "customer" ? "selected" : ""} onClick={() => setView("customer")}>গ্রাহক চ্যাট</button>
            <button className={view === "staff" ? "selected" : ""} onClick={() => setView("staff")}>স্টাফ পর্যালোচনা</button>
          </nav>
        </div>
      </header>

      
      {error && <div className="error-banner" role="alert">{error}</div>}

      {view === "customer" ? (
        <section className="customer-layout">
          <aside className="intro-card">
            <div className="eyebrow">গ্রাহক সহায়তা</div>
            <h1>কী জানতে চান?</h1>
            <p>মাছ, প্রতিদিনের দাম, ডেলিভারি বা অর্ডার সম্পর্কে জানতে আমাদের লিখুন।</p>
            <div className="suggestion-list">
              <button onClick={() => sendChat("কী কী মাছ আছে, দাম কত?")}>মাছ ও দাম জানতে চাই <span>→</span></button>
              <button onClick={() => sendChat("আমার অর্ডারের অবস্থা জানতে চাই")}>অর্ডারের অবস্থা জানতে চাই <span>→</span></button>
              <button onClick={() => sendChat("মাছ কি টাটকা?")}>মাছের সতেজতা সম্পর্কে জানতে চাই <span>→</span></button>
            </div>
          </aside>

          <section className="chat-card" aria-label="গ্রাহক চ্যাট">
            <div className="chat-heading"><div><strong>ফিশ ফেলো সহকারী</strong><span>সাধারণত দ্রুত উত্তর দেয়</span></div><span className="online-dot" /></div>
            <div className="messages" aria-live="polite">
              {messages.map((item, index) => (
                <article className={`message-row ${item.role}`} key={`${index}-${item.role}`}>
                  <div className="avatar">{item.role === "assistant" ? "মাছ" : "আপনি"}</div>
                  <div className="message-content">
                    <div className="message-bubble">{item.role === "assistant" ? item.answer || item.text : item.text}
                      {item.status === "needs_staff_review" && <span className="pending-label">স্টাফের পর্যালোচনায় আছে · অর্ডার নিশ্চিত নয়</span>}
                      {item.status === "completed" && item.decision && <span className="pending-label">স্টাফ ডেমো অনুরোধটি {item.decision === "approve" ? "অনুমোদন" : "প্রত্যাখ্যান"} করেছেন। অর্ডার নিশ্চিত হয়নি।</span>}
                    </div>
                  </div>
                </article>
              ))}
              {loading && <div className="typing-indicator">উত্তর তৈরি হচ্ছে…</div>}
            </div>
            <form className="composer" onSubmit={(event) => { event.preventDefault(); sendChat(); }}>
              <input value={message} onChange={(event) => setMessage(event.target.value)} placeholder="আপনার প্রশ্ন লিখুন…" aria-label="আপনার বার্তা" />
              <button className="send-button" type="submit" disabled={loading || !message.trim()}>পাঠান <span>↑</span></button>
            </form>
            <button className="order-toggle" onClick={() => setShowOrderForm((visible) => !visible)}>{showOrderForm ? "অনুরোধ ফর্ম বন্ধ করুন" : "+ অর্ডারের অনুরোধ পাঠান"}</button>
            {showOrderForm && <form className="order-form" onSubmit={prepareOrder}>
              <div className="order-form-heading"><strong>অর্ডারের অনুরোধ</strong><span>এটি শুধু পর্যালোচনার অনুরোধ, নিশ্চিত অর্ডার নয়।</span></div>
              <label>মাছ<select value={fishId} onChange={(event) => setFishId(event.target.value)}>{FISH_CHOICES.map((fish) => <option key={fish.id} value={fish.id}>{fish.name}</option>)}</select></label>
              <div className="form-row"><label>পরিমাণ (কেজি)<input type="number" min="0.1" step="0.1" value={quantity} onChange={(event) => setQuantity(event.target.value)} required /></label><label>ডেলিভারির এলাকা<input value={area} onChange={(event) => setArea(event.target.value)} placeholder="যেমন: চকবাজার" required /></label></div>
              <button className="primary-button" type="submit" disabled={loading}>পর্যালোচনার জন্য পাঠান</button>
            </form>}
          </section>
        </section>
      ) : (
        <section className="staff-layout">
          <div className="staff-heading"><div><div className="eyebrow">স্টাফ ব্যবস্থাপনা</div><h1>পর্যালোচনার অপেক্ষায় থাকা অনুরোধ</h1><p>অনুরোধ গ্রহণ বা প্রত্যাখ্যান করুন। গ্রহণ করলেই মাছের মজুত বা ডেলিভারি নিশ্চিত হয় না।</p></div><button className="refresh-button" onClick={loadReviews}>তালিকা হালনাগাদ ↻</button></div>
          {reviews.length === 0 ? <div className="empty-state"><div className="empty-icon">✓</div><h2>কোনো অনুরোধ অপেক্ষায় নেই</h2><p>গ্রাহকের পাঠানো অনুরোধ এখানে দেখা যাবে।</p></div> : <div className="review-list">{reviews.map((review) => <article className="review-card" key={review.conversation_id}>
            <div className="review-card-top"><div><span className="review-status">পর্যালোচনার অপেক্ষায়</span><h2>অর্ডারের অনুরোধ</h2></div><code>{review.conversation_id}</code></div>
            <div className="review-meta"><div><span>এলাকা</span><strong>{review.request.area}</strong></div><div><span>গ্রাহকের মন্তব্য</span><strong>{review.request.customer_note || "—"}</strong></div></div>
            <div className="review-items"><span>অনুরোধ করা মাছ</span>{review.request.items?.map((item, index) => { const fish = FISH_CHOICES.find((choice) => choice.id === item.fish_id); return <div key={index}><strong>{fish?.name || "অন্যান্য মাছ"}</strong><span>{item.quantity_kg} কেজি</span></div>; })}</div>
            <div className="review-warning">এই ডেমো অনুরোধ পর্যালোচনা করলেই অর্ডার নিশ্চিত হয় না বা মাছের প্রাপ্যতার নিশ্চয়তা দেয় না।</div>
            <div className="review-actions"><button className="reject-button" onClick={() => decideReview(review.conversation_id, "reject")}>অনুরোধ প্রত্যাখ্যান</button><button className="approve-button" onClick={() => decideReview(review.conversation_id, "approve")}>পরবর্তী পদক্ষেপের জন্য গ্রহণ</button></div>
          </article>)}</div>}
        </section>
      )}
      <footer className="footer"><span>ফিশ ফেলো · স্মার্ট অর্ডার সহকারী</span><span>ডেমোর জন্য তৈরি তথ্য</span></footer>
    </main>
  );
}

export default App;
