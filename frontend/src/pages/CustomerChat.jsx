import { useEffect, useRef, useState } from "react";
import { sendChatMessage } from "../lib/api.js";

function newConversationId() {
  return "web-" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

export default function CustomerChat() {
  const [conversationId] = useState(newConversationId);
  const [view, setView] = useState("chat"); // chat | order | submitted
  const [messages, setMessages] = useState([
    { from: "bot", text: "হ্যালো! কীভাবে সাহায্য করতে পারি? মাছ, দাম বা অর্ডার সম্পর্কে জিজ্ঞাসা করুন।" },
  ]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [fishId, setFishId] = useState("ilish");
  const [qty, setQty] = useState(2);
  const [area, setArea] = useState("");
  const [note, setNote] = useState("");
  const [submittedSummary, setSubmittedSummary] = useState("");
  const scrollRef = useRef(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [messages, view]);

  async function handleSend() {
    const text = input.trim();
    if (!text || sending) return;
    setMessages((m) => [...m, { from: "me", text }]);
    setInput("");
    setSending(true);
    try {
      const res = await sendChatMessage(conversationId, text);
      setMessages((m) => [...m, { from: "bot", text: res.answer }]);
    } catch {
      setMessages((m) => [...m, { from: "bot", text: "দুঃখিত, এখন উত্তর দেওয়া যাচ্ছে না। আবার চেষ্টা করুন।" }]);
    } finally {
      setSending(false);
    }
  }

  async function handleSubmitOrder() {
    setSending(true);
    try {
      await sendChatMessage(conversationId, "একটি অর্ডার অনুরোধ পাঠাতে চাই।", [
        {
          name: "prepare_order_request",
          arguments: {
            items: [{ fish_id: fishId, quantity_kg: Number(qty) }],
            area,
            customer_note: note,
          },
        },
      ]);
      setSubmittedSummary(`${fishId} (${qty} কেজি)${area ? " — " + area : ""}`);
      setView("submitted");
    } catch (err) {
      alert(err.message);
    } finally {
      setSending(false);
    }
  }

  return (
    <div style={styles.phone}>
      <div style={styles.header}>
        <div style={styles.headerRow}>
          <div style={styles.logo} />
          <div style={styles.brand}>Fish Fello</div>
        </div>
        <div style={styles.subtitle}>চট্টগ্রাম থেকে তাজা মাছ · Chattogram</div>
      </div>

      {view === "chat" && (
        <>
          <div style={styles.messages} ref={scrollRef}>
            {messages.map((m, i) => (
              <div key={i} style={{ display: "flex", justifyContent: m.from === "me" ? "flex-end" : "flex-start" }}>
                <div
                  style={{
                    maxWidth: "78%",
                    background: m.from === "me" ? "var(--me-bg)" : "var(--bubble-bg)",
                    color: m.from === "me" ? "var(--me-text)" : "var(--text)",
                    border: m.from === "me" ? "none" : "1px solid var(--border)",
                    padding: "10px 13px",
                    borderRadius: 14,
                    fontSize: 14.5,
                    lineHeight: 1.45,
                  }}
                >
                  {m.text}
                </div>
              </div>
            ))}
          </div>

          <div style={{ padding: "0 16px 10px" }}>
            <button style={styles.ctaButton} onClick={() => setView("order")}>
              স্টাফের কাছে অর্ডার অনুরোধ পাঠান
            </button>
          </div>

          <div style={styles.inputBar}>
            <input
              style={styles.input}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSend()}
              placeholder="মাছ, দাম বা ডেলিভারি নিয়ে জিজ্ঞাসা করুন…"
              aria-label="বার্তা লিখুন"
            />
            <button style={styles.sendButton} onClick={handleSend} aria-label="পাঠান" disabled={sending}>
              ➤
            </button>
          </div>
        </>
      )}

      {view === "order" && (
        <div style={styles.formView}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <button onClick={() => setView("chat")} aria-label="পেছনে যান" style={styles.backButton}>←</button>
            <div style={{ fontWeight: 600, fontSize: 16 }}>অর্ডার অনুরোধ তৈরি করুন</div>
          </div>

          <Field label="মাছ (fish id)">
            <input style={styles.textInput} value={fishId} onChange={(e) => setFishId(e.target.value)} />
          </Field>
          <Field label="পরিমাণ (কেজি)">
            <input style={styles.textInput} type="number" min="0.5" step="0.5" value={qty} onChange={(e) => setQty(e.target.value)} />
          </Field>
          <Field label="ডেলিভারি এলাকা">
            <input style={styles.textInput} placeholder="যেমন: আগ্রাবাদ, জিইসি" value={area} onChange={(e) => setArea(e.target.value)} />
          </Field>
          <Field label="নোট (ঐচ্ছিক)">
            <textarea style={styles.textInput} rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>

          <div style={styles.disclaimer}>
            এটি তাৎক্ষণিক অর্ডার নয়। স্টাফ পর্যালোচনা করে মজুত ও ডেলিভারি নিশ্চিত করার পর যোগাযোগ করবেন।
          </div>

          <button style={styles.ctaButton} onClick={handleSubmitOrder} disabled={sending}>
            স্টাফ রিভিউয়ের জন্য পাঠান
          </button>
        </div>
      )}

      {view === "submitted" && (
        <div style={styles.submittedView}>
          <div style={styles.checkCircle}>✓</div>
          <div style={{ fontWeight: 600, fontSize: 16 }}>অনুরোধ পাঠানো হয়েছে</div>
          <div style={{ fontSize: 13.5, color: "var(--muted)", textAlign: "center", lineHeight: 1.6, maxWidth: 280 }}>
            {submittedSummary} — স্টাফ এটি পর্যালোচনা করে মজুত ও ডেলিভারি নিশ্চিত করার পর আপনার সাথে যোগাযোগ করবেন। এটি এখনো নিশ্চিত অর্ডার নয়।
          </div>
          <button style={styles.secondaryButton} onClick={() => setView("chat")}>চ্যাটে ফিরে যান</button>
        </div>
      )}
    </div>
  );
}

function Field({ label, children }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <label style={{ fontSize: 13, color: "var(--muted)", fontWeight: 500 }}>{label}</label>
      {children}
    </div>
  );
}

const styles = {
  phone: { maxWidth: 480, margin: "0 auto", minHeight: "100vh", background: "var(--page-bg)", display: "flex", flexDirection: "column" },
  header: { background: "var(--header-bg)", padding: "18px 20px 16px", display: "flex", flexDirection: "column", gap: 2 },
  headerRow: { display: "flex", alignItems: "center", gap: 10 },
  logo: { width: 30, height: 30, borderRadius: "50%", background: "var(--accent)" },
  brand: { fontFamily: "'Fraunces', serif", fontWeight: 600, fontSize: 21, color: "#F6F1E7" },
  subtitle: { fontSize: 13, color: "#BBD6DE", marginLeft: 40 },
  messages: { flex: 1, overflowY: "auto", padding: "16px 16px 10px", display: "flex", flexDirection: "column", gap: 10 },
  ctaButton: { width: "100%", background: "var(--accent)", color: "#F3F8F9", border: "none", borderRadius: 12, padding: 11, fontWeight: 600, fontSize: 14.5 },
  inputBar: { background: "#FFFFFF", borderTop: "1px solid var(--border)", padding: "10px 14px", display: "flex", alignItems: "center", gap: 10 },
  input: { flex: 1, border: "1px solid var(--border)", borderRadius: 999, padding: "10px 14px", fontSize: 14, background: "#F3F8F9" },
  sendButton: { width: 38, height: 38, borderRadius: "50%", border: "none", background: "var(--header-bg)", color: "#F6F1E7" },
  formView: { flex: 1, overflowY: "auto", padding: "18px 18px 14px", display: "flex", flexDirection: "column", gap: 16 },
  backButton: { border: "none", background: "none", padding: 4 },
  textInput: { border: "1px solid var(--border)", borderRadius: 10, padding: "10px 12px", fontSize: 14, background: "#FFF", fontFamily: "inherit" },
  disclaimer: { background: "#F5EAD0", border: "1px solid #E2CE9C", borderRadius: 10, padding: "10px 12px", fontSize: 12.5, color: "#6B4F12", lineHeight: 1.5 },
  submittedView: { flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 14, padding: 32 },
  checkCircle: { width: 56, height: 56, borderRadius: "50%", background: "#DCEEE4", display: "flex", alignItems: "center", justifyContent: "center", color: "#2F6B52", fontWeight: 700 },
  secondaryButton: { marginTop: 6, background: "none", border: "1.5px solid var(--header-bg)", color: "var(--header-bg)", borderRadius: 10, padding: "9px 18px", fontWeight: 600, fontSize: 13.5 },
};