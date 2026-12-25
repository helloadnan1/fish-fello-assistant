import { useEffect, useRef, useState } from "react";
import { sendChatMessage, fetchInventory } from "../lib/api.js";
import { ShoppingCart, ShoppingBag, PackageCheck, Home } from "lucide-react";

const CONVERSATION_STORAGE_KEY = "fishFelloConversationId";
const CONVERSATION_CONTEXT_STORAGE_KEY = "fishFelloConversationContext";
const CHAT_MEMORY_RETENTION_MS = 30 * 24 * 60 * 60 * 1000;
const MEMORY_INTENTS = ["policy", "inventory", "chitchat"];
const MEMORY_LANGUAGES = ["Bangla", "Banglish", "English"];
const MEMORY_TOPICS = ["delivery", "freshness", "ordering", "general_policy"];

function newConversationId() {
  const randomId = globalThis.crypto?.randomUUID?.() || "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = Math.random() * 16 | 0;
    return (char === "x" ? random : (random & 0x3 | 0x8)).toString(16);
  });
  return `web-${Date.now()}-${randomId}`;
}

function conversationCreatedAt(conversationId) {
  const timestamp = conversationId.match(/^web-(\d{13})-[0-9a-f-]{36}$/i)?.[1];
  return timestamp ? Number(timestamp) : null;
}

function isConversationExpired(conversationId) {
  const createdAt = conversationCreatedAt(conversationId);
  return createdAt === null || Date.now() - createdAt >= CHAT_MEMORY_RETENTION_MS;
}

function getOrCreateConversationId() {
  const savedId = localStorage.getItem(CONVERSATION_STORAGE_KEY);
  if (savedId && !isConversationExpired(savedId)) {
    return savedId;
  }

  localStorage.removeItem(CONVERSATION_CONTEXT_STORAGE_KEY);
  const conversationId = newConversationId();
  localStorage.setItem(CONVERSATION_STORAGE_KEY, conversationId);
  return conversationId;
}

function sanitizeConversationContext(context) {
  if (!Array.isArray(context)) return [];
  return context
    .filter((turn) => (
      turn &&
      MEMORY_INTENTS.includes(turn.intent) &&
      MEMORY_LANGUAGES.includes(turn.language) &&
      (!turn.topic || MEMORY_TOPICS.includes(turn.topic)) &&
      Array.isArray(turn.fish_ids) &&
      turn.fish_ids.length <= 50 &&
      turn.fish_ids.every((id) => typeof id === "string" && /^[a-z0-9_-]{1,64}$/i.test(id))
    ))
    .slice(-6)
    .map((turn) => ({
      intent: turn.intent,
      language: turn.language,
      ...(turn.topic ? { topic: turn.topic } : {}),
      fish_ids: turn.fish_ids,
    }));
}

function getSavedConversationContext(conversationId) {
  const saved = localStorage.getItem(CONVERSATION_CONTEXT_STORAGE_KEY);
  if (!saved) return [];
  const parsed = JSON.parse(saved);
  if (!parsed || parsed.conversationId !== conversationId) return [];
  return sanitizeConversationContext(parsed.context);
}

const BD_PHONE_RE = /^01[3-9]\d{8}$/;

const DELIVERY_ZONES = [
  { id: "ctg_city", label: "চট্টগ্রাম শহরের ভেতরে — ৳১০০", charge: 100 },
  { id: "ctg_district", label: "চট্টগ্রাম জেলার ভেতরে (শহরের বাইরে) — ৳১৫০", charge: 150 },
  { id: "feni", label: "ফেনী — ৳২০০", charge: 200 },
];

const INPUT_CLS =
  "w-full border border-line rounded-[10px] px-3 py-2.5 text-[14px] bg-[#F6FAFB] text-ink font-sans focus:outline-none focus:border-accent";

export default function CustomerChat() {
  const [conversationId, setConversationId] = useState(getOrCreateConversationId);
  const [conversationContext, setConversationContext] = useState(() => getSavedConversationContext(conversationId));
  const [view, setView] = useState("chat"); // chat | order | submitted
  const [messages, setMessages] = useState([
    { from: "bot", text: "আসসালামু আলাইকুম, Fish Fello থেকে আসাদ বলছি। মাছ, মাছের ফ্রেশ ছবি, মাছের দাম, অর্ডার, ডেলিভারি - কোন বিষয়ে হেল্প করতে পারি?" },
  ]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [orderLines, setOrderLines] = useState([{ fishId: "", qty: 1 }]);
  const [fishList, setFishList] = useState([]);
  const [area, setArea] = useState("");
  const [deliveryZone, setDeliveryZone] = useState("");
  const [note, setNote] = useState("");
  const [submittedSummary, setSubmittedSummary] = useState("");
  const [submittedOrderId, setSubmittedOrderId] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [bkashTxnId, setBkashTxnId] = useState("");
  const [lightboxImage, setLightboxImage] = useState(null);
  const scrollRef = useRef(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [messages, view, sending]);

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

  const fishSubtotal = orderLines.reduce((sum, line) => {
    const fish = fishList.find((f) => f.id === line.fishId);
    if (!fish || !line.qty) return sum;
    return sum + fish.price_per_kg * Number(line.qty);
  }, 0);
  const selectedZone = DELIVERY_ZONES.find((z) => z.id === deliveryZone);
  const deliveryCharge = selectedZone ? selectedZone.charge : 0;
  const runningTotal = fishSubtotal + deliveryCharge;

  async function handleSend() {
    const text = input.trim();
    if (!text || sending) return;
    let activeConversationId = conversationId;
    let activeContext = conversationContext;
    if (isConversationExpired(conversationId)) {
      activeConversationId = newConversationId();
      activeContext = [];
      resetChat(activeConversationId);
    }
    setMessages((m) => [...m, { from: "me", text }]);
    setInput("");
    setSending(true);
    try {
      const res = await sendChatMessage(activeConversationId, text, [], activeContext);
      const nextContext = sanitizeConversationContext(res.conversation_context || activeContext);
      setMessages((m) => [...m, { from: "bot", text: res.answer, images: res.images || [] }]);
      setConversationContext(nextContext);
      try {
        localStorage.setItem(
          CONVERSATION_CONTEXT_STORAGE_KEY,
          JSON.stringify({ conversationId: activeConversationId, context: nextContext }),
        );
      } catch (error) {
        console.error("Could not save chat context in this browser.", error);
      }
    } catch (err) {
      const fallback = "দুঃখিত, এখন উত্তর দেওয়া যাচ্ছে না। আবার চেষ্টা করুন।";
      const msg = err?.message && !err.message.startsWith("Request failed") ? err.message : fallback;
      setMessages((m) => [...m, { from: "bot", text: msg }]);
    } finally {
      setSending(false);
    }
  }

  function resetChat(nextConversationId) {
    try {
      localStorage.setItem(CONVERSATION_STORAGE_KEY, nextConversationId);
      localStorage.setItem(
        CONVERSATION_CONTEXT_STORAGE_KEY,
        JSON.stringify({ conversationId: nextConversationId, context: [] }),
      );
    } catch (error) {
      console.error("Could not reset chat context in this browser.", error);
    }
    setConversationId(nextConversationId);
    setConversationContext([]);
    setMessages([
      { from: "bot", text: "আসসালামু আলাইকুম, Fish Fello থেকে আসাদ বলছি। মাছ, মাছের ফ্রেশ ছবি, মাছের দাম, অর্ডার, ডেলিভারি - কোন বিষয়ে হেল্প করতে পারি?" },
    ]);
    setInput("");
    setOrderLines([{ fishId: "", qty: 1 }]);
    setArea("");
    setDeliveryZone("");
    setNote("");
    setCustomerName("");
    setCustomerPhone("");
    setBkashTxnId("");
    setSubmittedSummary("");
    setSubmittedOrderId("");
    setView("chat");
  }

  async function handleSubmitOrder() {
    if (!customerName.trim()) {
      alert("নাম আবশ্যক।");
      return;
    }
    if (!BD_PHONE_RE.test(customerPhone.trim())) {
      alert("সঠিক ফোন নম্বর দিন — যেমন: 017XXXXXXXX");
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
    if (!deliveryZone) {
      alert("ডেলিভারি এলাকা ও চার্জ বাছাই করুন।");
      return;
    }
    if (!area.trim()) {
      alert("ডেলিভারি ঠিকানা আবশ্যক।");
      return;
    }
    if (!bkashTxnId.trim()) {
      alert("বিকাশ ট্রানজেকশন নম্বর আবশ্যক।");
      return;
    }

    setSending(true);
    try {
      const res = await sendChatMessage(conversationId, "একটি অর্ডার অনুরোধ পাঠাতে চাই।", [
        {
          name: "prepare_order_request",
          arguments: {
            items,
            area: area.trim(),
            delivery_charge: deliveryCharge,
            customer_name: customerName.trim(),
            customer_phone: customerPhone.trim(),
            bkash_transaction_id: bkashTxnId.trim(),
            customer_note: note,
          },
        },
      ], conversationContext);
      const orderId = res?.pending_review?.request?.order_id || "";
      setSubmittedOrderId(orderId);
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
    <div className="h-dvh overflow-hidden max-w-[480px] mx-auto bg-page flex flex-col">
      <header className="shrink-0 bg-header px-5 py-3.5 flex items-center gap-3">
        <img src="/logo.png" alt="Fish Fello" className="w-11 h-11 rounded-lg bg-white object-contain p-1 shrink-0" />
        <div className="flex flex-col gap-0.5">
          <div className="font-brand font-semibold text-[21px] text-[#F6F1E7] leading-tight">Fish Fello</div>
          <div className="text-[12.5px] text-[#BBD6DE] leading-snug">সতেজ ও ফরমালিন মুক্ত মাছ - সাগর থেকে আড়ৎ হয়ে সোজা আপনার হাঁড়িতে</div>
        </div>
      </header>

      {view === "chat" && (
        <>
          <div className="flex-1 overflow-y-auto px-4 pt-4 pb-2.5 flex flex-col gap-2.5" ref={scrollRef}>
            {messages.map((m, i) => (
              <div key={i} className={`flex ${m.from === "me" ? "justify-end" : "justify-start"}`}>
                <div
                  className={`max-w-[78%] px-[13px] py-2.5 rounded-[14px] text-[14.5px] leading-[1.45] whitespace-pre-line ${m.from === "me"
                    ? "bg-me text-me-text"
                    : "bg-white text-ink border border-line"
                    }`}
                >
                  <div>{renderFormattedText(m.text)}</div>
                  {m.images && m.images.length > 0 && (
                    <div className="flex flex-col gap-2 mt-2.5">
                      {m.images.map((img, idx) => (
                        <img
                          key={idx}
                          src={img.url}
                          alt={img.name_bn || "মাছের ছবি"}
                          onClick={() => setLightboxImage(img)}
                          className="w-full max-h-[260px] object-cover rounded-[10px] border border-line block cursor-pointer"
                        />
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {sending && (
              <div className="flex justify-start">
                <div
                  aria-label="উত্তর তৈরি হচ্ছে"
                  className="bg-white border border-line px-[15px] py-3 rounded-[14px] inline-flex items-center gap-[5px]"
                >
                  <span className="typing-dot" />
                  <span className="typing-dot" />
                  <span className="typing-dot" />
                </div>
              </div>
            )}
          </div>

          <div className="shrink-0 px-4 pb-2.5">
            <button
              className="w-full bg-accent text-[#F3F8F9] border-none rounded-xl p-[11px] font-semibold text-[14.5px] hover:opacity-95 transition flex items-center justify-center gap-2"
              onClick={() => setView("order")}
            >
              <ShoppingCart size={18} />
              মাছ অর্ডার করুন
            </button>
          </div>

          <div className="shrink-0 bg-white border-t border-line px-3.5 py-2.5 flex items-center gap-2.5">
            <input
              className="flex-1 border border-line rounded-full px-3.5 py-2.5 text-[14px] bg-[#F3F8F9] text-ink focus:outline-none focus:border-accent"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSend()}
              placeholder="মাছ, দাম বা ডেলিভারি নিয়ে জিজ্ঞাসা করুন…"
              aria-label="বার্তা লিখুন"
            />
            <button
              className="w-[38px] h-[38px] rounded-full border-none bg-header text-[#F6F1E7] flex items-center justify-center shrink-0 disabled:opacity-50"
              onClick={handleSend}
              aria-label="পাঠান"
              disabled={sending}
            >
              ➤
            </button>
          </div>
        </>
      )}

      {view === "order" && (
        <>
          <div className="flex-1 overflow-y-auto px-[18px] pt-[18px] pb-3.5 flex flex-col gap-4">
            <div className="flex items-center gap-2.5">
              <button
                onClick={() => setView("chat")}
                aria-label="পেছনে যান"
                className="border-none bg-transparent p-1 text-ink text-lg"
              >
                ←
              </button>
              <div className="font-semibold text-[16px] text-ink">অর্ডার করতে ফর্মটি পূরণ করুন</div>
            </div>

            <Field label="আপনার নাম" required>
              <input className={INPUT_CLS} value={customerName} onChange={(e) => setCustomerName(e.target.value)} />
            </Field>
            <Field label="মোবাইল নম্বর" required>
              <input
                className={INPUT_CLS}
                type="tel"
                inputMode="numeric"
                maxLength={11}
                value={customerPhone}
                onChange={(e) => setCustomerPhone(e.target.value.replace(/\D/g, ""))}
                placeholder="যেমন: 018XXXXXXXX"
              />
            </Field>

            <Field label="মাছ বাছাই করুন" required>
              <div className="flex flex-col gap-2.5">
                <div className="grid grid-cols-[2fr_1fr_26px] gap-2 text-[12px] text-muted font-medium px-0.5">
                  <span>মাছ</span>
                  <span>পরিমাণ (কেজি)</span>
                  <span />
                </div>
                {orderLines.map((line, i) => (
                  <div key={i} className="grid grid-cols-[2fr_1fr_26px] gap-2 items-center">
                    <select
                      className={`${INPUT_CLS} min-w-0`}
                      value={line.fishId}
                      onChange={(e) => updateLine(i, "fishId", e.target.value)}
                    >
                      <option value="" disabled>মাছ - ৳/কেজি</option>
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
                      className={`${INPUT_CLS} min-w-0`}
                      type="number"
                      min="0.5"
                      step="0.5"
                      value={line.qty}
                      onChange={(e) => updateLine(i, "qty", e.target.value)}
                    />
                    {orderLines.length > 1 ? (
                      <button
                        type="button"
                        onClick={() => removeLine(i)}
                        className="border-none bg-transparent p-1 text-ink shrink-0"
                        aria-label="মুছুন"
                      >
                        ✕
                      </button>
                    ) : (
                      <span />
                    )}
                  </div>
                ))}
                <button
                  type="button"
                  onClick={addLine}
                  className="mt-1.5 bg-page border-[1.5px] border-accent text-header rounded-[10px] px-[18px] py-[9px] font-semibold text-[13.5px]"
                >
                  + আরেকটি মাছ যোগ করুন
                </button>
              </div>
            </Field>

            <Field label="ডেলিভারি চার্জ" required>
              <select
                className={INPUT_CLS}
                value={deliveryZone}
                onChange={(e) => setDeliveryZone(e.target.value)}
              >
                <option value="" disabled>ডেলিভারি এলাকা বাছাই করুন</option>
                {DELIVERY_ZONES.map((z) => (
                  <option key={z.id} value={z.id}>
                    {z.label}
                  </option>
                ))}
              </select>
            </Field>

            <div className="flex items-center justify-between bg-header text-[#F6F1E7] rounded-xl px-4 py-3 text-[14.5px] font-semibold">
              <span>{deliveryCharge > 0 ? `মোট (ডেলিভারি ৳${deliveryCharge} সহ)` : "মোট"}</span>
              <span className="text-[19px] font-bold">৳{runningTotal.toFixed(2)}</span>
            </div>

            <div className="bg-page border-[1.5px] border-accent rounded-xl px-3.5 py-3">
              <div className="flex flex-col gap-0.5 mb-1.5">
                <span className="text-[12.5px] text-ink leading-[1.5]">বিকাশ নম্বর (Send Money)</span>
                <span className="text-[18px] font-bold text-header tracking-wide">
                  {import.meta.env.VITE_SHOP_BKASH_NUMBER}
                </span>
              </div>
              <div className="text-[12.5px] text-ink leading-[1.5]">
                উপরের নম্বরে মোট টাকা সেন্ড মানি করে ট্রানজেকশন নম্বর লিখুন।
              </div>
            </div>

            <Field label="বিকাশ ট্রানজেকশন নম্বর" required>
              <input
                className={INPUT_CLS}
                value={bkashTxnId}
                onChange={(e) => setBkashTxnId(e.target.value)}
                placeholder="যেমন: 8N7A6B5C4D"
              />
            </Field>

            <Field label="ডেলিভারি ঠিকানা" required>
              <input
                className={INPUT_CLS}
                placeholder="যেমন: ফ্ল্যাট ক, রোড খ, খুলশী আবাসিক এলাকা, খুলশী"
                value={area}
                onChange={(e) => setArea(e.target.value)}
              />
            </Field>
            <Field label="নোট (ঐচ্ছিক)">
              <textarea className={INPUT_CLS} rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
            </Field>

            <div className="bg-page border-[1.5px] border-accent rounded-xl px-[13px] py-[11px] text-[13px] font-medium text-header leading-[1.55]">
              অর্ডার সম্পন্ন করার পর আপনাকে মোবাইল নম্বরে কল করে ডেলিভারি কনফার্ম করা হবে।
            </div>
          </div>

          <div className="shrink-0 px-[18px] pt-2 pb-3.5">
            <button
              className="w-full bg-accent text-[#F3F8F9] border-none rounded-xl p-[11px] font-semibold text-[14.5px] disabled:opacity-50 flex items-center justify-center gap-2"
              onClick={handleSubmitOrder}
              disabled={sending}
            >
              <ShoppingBag size={18} />
              অর্ডার কনফার্ম করুন
            </button>
          </div>
        </>
      )}

      {view === "submitted" && (
        <div className="flex-1 overflow-y-auto flex flex-col items-center justify-center gap-3.5 p-8">
          <div className="w-14 h-14 rounded-full bg-[#DCEEE4] flex items-center justify-center text-[#2F6B52]">
            <PackageCheck size={28} />
          </div>
          <div className="font-semibold text-[16px] text-ink">অর্ডার সম্পন্ন হয়েছে</div>
          {submittedOrderId && (
            <div className="w-full max-w-[300px] bg-page border-[1.5px] border-accent rounded-xl px-4 py-3 text-center">
              <div className="text-[12.5px] text-muted">আপনার অর্ডার আইডি</div>
              <div className="text-[20px] font-bold text-header tracking-wide mt-0.5">{submittedOrderId}</div>
              <div className="text-[12px] text-ink mt-1 leading-[1.45]">
                অর্ডার আইডিটি সংরক্ষণ করুন। পরবর্তীতে চ্যাটে আইডি লিখে সেন্ড করলে অর্ডার কনফার্ম বা বাতিল হয়েছে কিনা জানতে পারবেন।
              </div>
            </div>
          )}
          <div className="text-[13.5px] text-muted text-center leading-[1.6] max-w-[280px]">
            <strong className="text-ink font-semibold">{submittedSummary}</strong> — মাছের মজুত ও ডেলিভারি নিশ্চয়তার ভিত্তিতে আপনার মোবাইল নম্বরে যোগাযোগ করা হবে।
          </div>
          <button
            className="mt-1.5 bg-page border-[1.5px] border-accent text-header rounded-[10px] px-[18px] py-[9px] font-semibold text-[13.5px] flex items-center gap-2"
            onClick={() => setView("chat")}
          >
            <Home size={16} />
            চ্যাটে ফিরে যান
          </button>
        </div>
      )}
      {lightboxImage && (
        <div
          onClick={() => setLightboxImage(null)}
          className="fixed inset-0 z-[1000] bg-header/90 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label={lightboxImage.name_bn || "মাছের ছবি"}
        >
          <button
            type="button"
            onClick={() => setLightboxImage(null)}
            className="absolute top-4 right-4 w-[38px] h-[38px] rounded-full border-none bg-white/20 text-white text-lg font-bold flex items-center justify-center"
            aria-label="বন্ধ করুন"
          >
            ✕
          </button>
          <img
            src={lightboxImage.url}
            alt={lightboxImage.name_bn || "মাছের ছবি"}
            onClick={(e) => e.stopPropagation()}
            className="max-w-[94vw] max-h-[86vh] object-contain rounded-xl shadow-2xl"
          />
        </div>
      )}
    </div>
  );
}

function Field({ label, required, children }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-[13px] text-ink font-semibold">
        {label}
        {required && <span className="text-red-600 ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

function renderFormattedText(text) {
  const parts = String(text || "").split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-bold">{part.slice(2, -2)}</strong>
    ) : (
      part
    )
  );
}