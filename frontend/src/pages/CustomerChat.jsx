import { useEffect, useRef, useState } from "react";
import { sendChatMessage, fetchInventory } from "../lib/api.js";

function newConversationId() {
  return "web-" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

const BD_PHONE_RE = /^01[3-9]\d{8}$/;

export default function CustomerChat() {
  const [conversationId] = useState(newConversationId);
  const [view, setView] = useState("chat"); // chat | order | submitted
  const [messages, setMessages] = useState([
    { from: "bot", text: "হ্যালো! কীভাবে সাহায্য করতে পারি? মাছ, দাম বা অর্ডার সম্পর্কে জিজ্ঞাসা করুন।" },
  ]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [orderLines, setOrderLines] = useState([{ fishId: "", qty: 1 }]);
  const [fishList, setFishList] = useState([]);
  const [area, setArea] = useState("");
  const [note, setNote] = useState("");
  const [submittedSummary, setSubmittedSummary] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [bkashTxnId, setBkashTxnId] = useState("");
  const scrollRef = useRef(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [messages, view]);

  useEffect(() => {
    fetchInventory().then(setFishList).catch(() => setFishList([]));
  }, []);

  function updateLine(index, field, value) {
    setOrderLines((lines) => lines.map((line, i) => (i === index ? { ...line, [field]: value } : line)));
  }

  function addLine() {
    setOrderLines((lines) => [...lines, { fishId: "", qty: 1 }]);
  }

  function removeLine(index) {
    setOrderLines((lines) => lines.filter((_, i) => i !== index));
  }

  const runningTotal = orderLines.reduce((sum, line) => {
    const fish = fishList.find((f) => f.id === line.fishId);
    if (!fish || !line.qty) return sum;
    return sum + fish.price_per_kg * Number(line.qty);
  }, 0);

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
    if (!customerName.trim()) {
      alert("নাম আবশ্যক।");
      return;
    }
    if (!BD_PHONE_RE.test(customerPhone.trim())) {
      alert("সঠিক ফোন নম্বর দিন (১১ সংখ্যা, 01 দিয়ে শুরু) — যেমন: 017XXXXXXXX");
      return;
    }
    const items = orderLines
      .filter((line) => line.fishId && Number(line.qty) > 0)
      .map((line) => ({ fish_id: line.fishId, quantity_kg: Number(line.qty) }));
    if (items.length === 0) {
      alert("অন্তত একটি মাছ বাছাই করুন।");
      return;
    }
    const fishIds = items.map((it) => it.fish_id);
    if (new Set(fishIds).size !== fishIds.length) {
      alert("একই মাছ একাধিকবার বাছাই করা হয়েছে। প্রতিটি সারিতে ভিন্ন মাছ নির্বাচন করুন।");
      return;
    }
    if (!bkashTxnId.trim()) {
      alert("বিকাশ ট্রানজেকশন নম্বর আবশ্যক।");
      return;
    }

    setSending(true);
    try {
      await sendChatMessage(conversationId, "একটি অর্ডার অনুরোধ পাঠাতে চাই।", [
        {
          name: "prepare_order_request",
          arguments: {
            items,
            area,
            customer_name: customerName.trim(),
            customer_phone: customerPhone.trim(),
            bkash_transaction_id: bkashTxnId.trim(),
            customer_note: note,
          },
        },
      ]);
      const summary = items
        .map((it) => `${fishList.find((f) => f.id === it.fish_id)?.name_bn || it.fish_id} (${it.quantity_kg} কেজি)`)
        .join(", ");
      setSubmittedSummary(`${summary}${area ? " — " + area : ""}`);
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
            <div style={{ fontWeight: 600, fontSize: 16, color: "var(--text)" }}>অর্ডার অনুরোধ তৈরি করুন</div>
          </div>

          <Field label="আপনার নাম">
            <input style={styles.textInput} value={customerName} onChange={(e) => setCustomerName(e.target.value)} />
          </Field>
          <Field label="ফোন নম্বর">
            <input
              style={styles.textInput}
              type="tel"
              inputMode="numeric"
              maxLength={11}
              value={customerPhone}
              onChange={(e) => setCustomerPhone(e.target.value.replace(/\D/g, ""))}
              placeholder="01XXXXXXXXX"
            />
          </Field>

          <Field label="মাছ নির্বাচন করুন">
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {orderLines.map((line, i) => (
                <div key={i} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <select
                    style={{ ...styles.textInput, flex: 2, minWidth: 0, width: "100%" }}
                    value={line.fishId}
                    onChange={(e) => updateLine(i, "fishId", e.target.value)}
                  >
                    <option value="" disabled>মাছ বাছাই করুন</option>
                    {fishList.map((item) => {
                      const pickedElsewhere = orderLines.some((l, j) => j !== i && l.fishId === item.id);
                      return (
                        <option key={item.id} value={item.id} disabled={pickedElsewhere}>
                          {item.name_bn} — ৳{item.price_per_kg}/কেজি{pickedElsewhere ? " (নির্বাচিত)" : ""}
                        </option>
                      );
                    })}
                  </select>
                  <input
                    style={{ ...styles.textInput, flex: 1, minWidth: 0, width: "100%" }}
                    type="number"
                    min="0.5"
                    step="0.5"
                    value={line.qty}
                    onChange={(e) => updateLine(i, "qty", e.target.value)}
                  />
                  {orderLines.length > 1 && (
                    <button type="button" onClick={() => removeLine(i)} style={{ ...styles.backButton, flexShrink: 0 }} aria-label="মুছুন">✕</button>
                  )}
                </div>
              ))}
              <button type="button" onClick={addLine} style={styles.secondaryButton}>+ আরেকটি মাছ যোগ করুন</button>
            </div>
          </Field>

          <div style={styles.totalBox}>
            <span>মোট</span>
            <span style={styles.totalAmount}>৳{runningTotal.toFixed(2)}</span>
          </div>

          <div style={styles.bkashCard}>
            <div style={styles.bkashCardRow}>
              <span style={styles.bkashCardLabel}>শপের বিকাশ নম্বর (Send Money)</span>
              <span style={styles.bkashCardNumber}>{import.meta.env.VITE_SHOP_BKASH_NUMBER}</span>
            </div>
            <div style={styles.bkashCardHint}>উপরের নম্বরে মোট পরিমাণ বিকাশ করে নিচে ট্রানজেকশন নম্বর লিখুন।</div>
            <input
              style={{ ...styles.textInput, background: "#FFFFFF", marginTop: 10 }}
              value={bkashTxnId}
              onChange={(e) => setBkashTxnId(e.target.value)}
              placeholder="বিকাশ ট্রানজেকশন নম্বর, যেমন: 8N7A6B5C4D"
            />
          </div>

          <Field label="ডেলিভারি ঠিকানা">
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
          <div style={{ fontWeight: 600, fontSize: 16, color: "var(--text)" }}>অনুরোধ পাঠানো হয়েছে</div>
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
      <label style={{ fontSize: 13, color: "var(--text)", fontWeight: 600 }}>{label}</label>
      {children}
    </div>
  );
}

const styles = {
  phone: {
    maxWidth: 480,
    margin: "0 auto",
    height: "100vh",
    overflowY: "auto",
    background: "var(--page-bg)",
    display: "flex",
    flexDirection: "column",
  },
  header: {
    position: "sticky",
    top: 0,
    zIndex: 10,
    background: "var(--header-bg)",
    padding: "18px 20px 16px",
    display: "flex",
    flexDirection: "column",
    gap: 2,
  },
  headerRow: { display: "flex", alignItems: "center", gap: 10 },
  logo: { width: 30, height: 30, borderRadius: "50%", background: "var(--accent)" },
  brand: { fontFamily: "'Fraunces', serif", fontWeight: 600, fontSize: 21, color: "#F6F1E7" },
  subtitle: { fontSize: 13, color: "#BBD6DE", marginLeft: 40 },
  messages: { flex: 1, padding: "16px 16px 10px", display: "flex", flexDirection: "column", gap: 10 },
  ctaButton: { width: "100%", background: "var(--accent)", color: "#F3F8F9", border: "none", borderRadius: 12, padding: 11, fontWeight: 600, fontSize: 14.5 },
  inputBar: { background: "#FFFFFF", borderTop: "1px solid var(--border)", padding: "10px 14px", display: "flex", alignItems: "center", gap: 10, position: "sticky", bottom: 0 },
  input: { flex: 1, border: "1px solid var(--border)", borderRadius: 999, padding: "10px 14px", fontSize: 14, background: "#F3F8F9", color: "var(--text)" },
  sendButton: { width: 38, height: 38, borderRadius: "50%", border: "none", background: "var(--header-bg)", color: "#F6F1E7" },
  formView: { flex: 1, padding: "18px 18px 14px", display: "flex", flexDirection: "column", gap: 16 },
  backButton: { border: "none", background: "none", padding: 4, color: "var(--text)" },
  textInput: {
    border: "1px solid var(--border)",
    borderRadius: 10,
    padding: "10px 12px",
    fontSize: 14,
    background: "#F6FAFB",
    color: "var(--text)",
    fontFamily: "inherit",
  },
  totalBox: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    background: "var(--header-bg)",
    color: "#F6F1E7",
    borderRadius: 12,
    padding: "12px 16px",
    fontSize: 14.5,
    fontWeight: 600,
  },
  totalAmount: { fontSize: 19, fontWeight: 700 },
  bkashCard: {
    background: "#EFF7F4",
    border: "1px solid #BFE0D4",
    borderRadius: 12,
    padding: "12px 14px",
  },
  bkashCardRow: { display: "flex", flexDirection: "column", gap: 2, marginBottom: 6 },
  bkashCardLabel: { fontSize: 12.5, color: "var(--muted)", fontWeight: 500 },
  bkashCardNumber: { fontSize: 18, fontWeight: 700, color: "#1C6E4A", letterSpacing: 0.5 },
  bkashCardHint: { fontSize: 12.5, color: "var(--text)", lineHeight: 1.5 },
  disclaimer: { background: "#F5EAD0", border: "1px solid #E2CE9C", borderRadius: 10, padding: "10px 12px", fontSize: 12.5, color: "#6B4F12", lineHeight: 1.5 },
  submittedView: { flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 14, padding: 32 },
  checkCircle: { width: 56, height: 56, borderRadius: "50%", background: "#DCEEE4", display: "flex", alignItems: "center", justifyContent: "center", color: "#2F6B52", fontWeight: 700 },
  secondaryButton: {
    marginTop: 6,
    background: "#EAF2F4",
    border: "1.5px solid var(--accent)",
    color: "var(--header-bg)",
    borderRadius: 10,
    padding: "9px 18px",
    fontWeight: 600,
    fontSize: 13.5,
    fontFamily: "inherit",
  },
};