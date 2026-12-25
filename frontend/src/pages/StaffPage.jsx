import { useEffect, useState } from "react";
import {
  getStaffKey,
  setStaffKey,
  fetchPendingReviews,
  fetchNotificationCount,
  decideReview,
  updateStock,
  uploadFishImages,
  fetchStaffStockList,
} from "../lib/api.js";

const EMPTY_STOCK_FORM = {
  fish_id: "",
  banglish_tag: "",
  name_bn: "",
  name_variants: "",
  price_per_kg: "",
  stock_kg: "",
  listed: true,
};

const INPUT_CLS =
  "w-full border border-line rounded-[10px] px-3 py-2.5 text-[14px] bg-[#F6FAFB] text-ink font-sans focus:outline-none focus:border-accent";

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = atob(base64);
  return Uint8Array.from([...rawData].map((c) => c.charCodeAt(0)));
}

async function subscribeToPush() {
  const registration = await navigator.serviceWorker.register("/sw.js");
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new Error("Notification permission denied.");

  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: urlBase64ToUint8Array(import.meta.env.VITE_VAPID_PUBLIC_KEY),
  });

  const json = subscription.toJSON();
  await fetch(`${import.meta.env.VITE_API_BASE_URL || ""}/staff/push/subscribe`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Staff-Key": getStaffKey() },
    body: JSON.stringify({
      endpoint: json.endpoint,
      p256dh: json.keys.p256dh,
      auth: json.keys.auth,
    }),
  });
}

export default function StaffPage() {
  const [key, setKey] = useState(getStaffKey());
  const [keyInput, setKeyInput] = useState("");
  const [reviews, setReviews] = useState([]);
  const [count, setCount] = useState(0);
  const [error, setError] = useState("");

  const [stockMode, setStockMode] = useState("add"); // "add" | "correct"
  const [stockList, setStockList] = useState([]);
  const [stockForm, setStockForm] = useState(EMPTY_STOCK_FORM);
  const [stockMsg, setStockMsg] = useState("");

  const [imageFishId, setImageFishId] = useState("");
  const [imageFiles, setImageFiles] = useState([]);
  const [imageMsg, setImageMsg] = useState("");
  const [imageUrls, setImageUrls] = useState([]);

  function saveKey(e) {
    if (e) e.preventDefault();
    setStaffKey(keyInput.trim());
    setKey(keyInput.trim());
  }

  async function loadReviews() {
    try {
      setReviews(await fetchPendingReviews());
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadStockList() {
    try {
      setStockList(await fetchStaffStockList());
    } catch {
      // leave stale list on transient errors
    }
  }

  useEffect(() => {
    if (!key) return;
    loadReviews();
    loadStockList();
    const poll = setInterval(async () => {
      try {
        setCount((await fetchNotificationCount()).pending_reviews);
        await loadReviews();
      } catch {
        // ignore transient poll errors
      }
    }, 12000);
    return () => clearInterval(poll);
  }, [key]);

  async function handleDecision(conversationId, decision) {
    try {
      await decideReview(conversationId, decision);
      await loadReviews();
    } catch (err) {
      alert(err.message);
    }
  }

  function switchStockMode(mode) {
    setStockMode(mode);
    setStockForm(EMPTY_STOCK_FORM);
  }

  function handlePickExistingFish(fishId) {
    const found = stockList.find((f) => f.fish_id === fishId);
    if (!found) return;
    setStockForm({
      fish_id: found.fish_id,
      banglish_tag: "",
      name_bn: found.name_bn,
      name_variants: (found.name_variants || []).join(", "),
      price_per_kg: String(found.price_per_kg),
      stock_kg: String(found.stock_kg),
      listed: found.listed,
    });
  }

  function parseVariants(text) {
    return text
      ? text.split(",").map((s) => s.trim()).filter(Boolean)
      : [];
  }

  async function handleStockSubmit(e) {
    e.preventDefault();
    try {
      const nameVariants = parseVariants(stockForm.name_variants);
      const payload =
        stockMode === "correct"
          ? {
            fish_id: stockForm.fish_id,
            name_bn: stockForm.name_bn,
            name_variants: nameVariants,
            price_per_kg: Number(stockForm.price_per_kg),
            stock_kg: Number(stockForm.stock_kg),
            listed: stockForm.listed,
          }
          : {
            banglish_tag: stockForm.banglish_tag,
            name_bn: stockForm.name_bn,
            name_variants: nameVariants,
            price_per_kg: Number(stockForm.price_per_kg),
            stock_kg: Number(stockForm.stock_kg),
            listed: stockForm.listed,
          };
      const res = await updateStock([payload]);
      setStockMsg(
        res.created.length
          ? `নতুন যোগ হয়েছে: ${res.created.join(", ")}`
          : `আপডেট হয়েছে: ${res.updated.join(", ")}`
      );
      setStockForm(EMPTY_STOCK_FORM);
      await loadStockList();
    } catch (err) {
      setStockMsg("ব্যর্থ: " + err.message);
    }
  }

  async function handleImageUpload(e) {
    e.preventDefault();
    if (!imageFishId.trim()) {
      setImageMsg("আগে fish_id লিখুন।");
      return;
    }
    if (imageFiles.length === 0 || imageFiles.length > 5) {
      setImageMsg("১ থেকে ৫টি ছবি নির্বাচন করুন।");
      return;
    }
    try {
      const res = await uploadFishImages(imageFishId.trim(), imageFiles);
      setImageUrls(res.image_urls);
      setImageMsg(`${res.image_urls.length}টি ছবি আপলোড হয়েছে।`);
    } catch (err) {
      setImageMsg("ব্যর্থ: " + err.message);
    }
  }

  if (!key) {
    return (
      <div className="min-h-screen bg-page flex flex-col items-center justify-center p-4">
        <div className="w-full max-w-[380px] bg-white border border-line rounded-2xl overflow-hidden shadow-sm">
          <div className="bg-header px-5 py-4 flex items-center gap-2.5">
            <img src="/logo.png" alt="Fish Fello" className="w-9 h-9 rounded-lg bg-white object-contain p-0.5 shrink-0" />
            <div>
              <div className="font-brand font-semibold text-[19px] text-[#F6F1E7]">Fish Fello</div>
              <div className="text-[12px] text-[#BBD6DE]">Staff Portal</div>
            </div>
          </div>
          <form onSubmit={saveKey} className="p-5 flex flex-col gap-3.5">
            <h2 className="text-[16px] font-semibold text-ink m-0">Staff Login</h2>
            <input
              type="password"
              placeholder="Staff key"
              value={keyInput}
              onChange={(e) => setKeyInput(e.target.value)}
              className={INPUT_CLS}
            />
            <button
              type="submit"
              className="w-full bg-accent text-[#F3F8F9] border-none rounded-xl py-2.5 font-semibold text-[14.5px] hover:opacity-95 transition"
            >
              Enter
            </button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-page">
      <div className="max-w-[720px] mx-auto min-h-screen flex flex-col">
        <header className="sticky top-0 z-10 bg-header px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <img src="/logo.png" alt="Fish Fello" className="w-11 h-11 rounded-lg bg-white object-contain p-1 shrink-0" />
            <div className="flex flex-col gap-0.5">
              <div className="font-brand font-semibold text-[21px] text-[#F6F1E7] leading-tight">Fish Fello</div>
              <div className="text-[13px] text-[#BBD6DE] leading-snug">Staff Dashboard</div>
            </div>
          </div>
          {count > 0 && (
            <span className="bg-[#C0392B] text-white rounded-full px-3 py-0.5 text-[13px] font-semibold">
              {count} pending
            </span>
          )}
        </header>

        <main className="flex-1 p-4 flex flex-col gap-5">
          <button
            onClick={() => subscribeToPush().then(() => alert("নোটিফিকেশন চালু হয়েছে।")).catch((err) => alert(err.message))}
            className="bg-page border-[1.5px] border-accent text-header rounded-[10px] px-4 py-2 font-semibold text-[13.5px] mb-4 self-start"
          >
            🔔 অর্ডার নোটিফিকেশন চালু করুন
          </button>

          {error && (
            <div className="bg-[#FDF2F2] border border-[#F5C2C2] text-[#A92B2B] rounded-xl px-4 py-3 text-[13.5px] font-medium">
              {error}
            </div>
          )}

          {/* Pending Reviews */}
          <section className="bg-white border border-line rounded-2xl p-4 flex flex-col gap-3">
            <h3 className="text-[16px] font-semibold text-ink m-0">Pending reviews</h3>
            {reviews.length === 0 && (
              <p className="text-[14px] text-muted m-0">No pending reviews.</p>
            )}
            <div className="flex flex-col gap-3">
              {reviews.map((r) => (
                <div
                  key={r.conversation_id}
                  className="bg-[#F6FAFB] border border-line rounded-xl p-3.5 flex flex-col gap-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <strong className="text-[15px] text-header">{r.request.order_id}</strong>
                    <span className="text-[13px] text-muted">{r.request.area}</span>
                  </div>
                  <ul className="m-0 pl-5 text-[13.5px] text-ink space-y-0.5">
                    {(r.request.items || []).map((item, i) => (
                      <li key={i}>
                        {item.fish_id}: {item.quantity_kg} kg @ ৳{item.price_per_kg}/kg
                      </li>
                    ))}
                  </ul>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13.5px] pt-1 border-t border-line/70">
                    <div>
                      <span className="text-muted">মোট: </span>
                      <strong className="text-header">৳{Number(r.request.total_price || 0).toFixed(2)}</strong>
                    </div>
                    <div>
                      <span className="text-muted">বিকাশ ট্রানজেকশন: </span>
                      <strong className="text-[#1C6E4A]">{r.request.bkash_transaction_id || "—"}</strong>
                    </div>
                  </div>
                  {r.request.customer_note && (
                    <div className="text-[13px] text-muted">Note: {r.request.customer_note}</div>
                  )}
                  <div className="flex gap-2.5 pt-1">
                    <button
                      onClick={() => handleDecision(r.conversation_id, "approve")}
                      className="flex-1 bg-accent text-[#F3F8F9] border-none rounded-[10px] py-2 font-semibold text-[13.5px] hover:opacity-95 transition"
                    >
                      Approve
                    </button>
                    <button
                      onClick={() => handleDecision(r.conversation_id, "reject")}
                      className="flex-1 bg-page border-[1.5px] border-line text-ink rounded-[10px] py-2 font-semibold text-[13.5px] hover:border-accent transition"
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Stock Management */}
          <section className="bg-white border border-line rounded-2xl p-4 flex flex-col gap-3.5">
            <h3 className="text-[16px] font-semibold text-ink m-0">Stock</h3>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => switchStockMode("add")}
                className={`flex-1 rounded-[10px] px-3 py-2 text-[13.5px] transition border ${stockMode === "add"
                  ? "bg-header text-[#F6F1E7] border-header font-semibold"
                  : "bg-page text-ink border-line font-medium"
                  }`}
              >
                নতুন মাছ যোগ করুন
              </button>
              <button
                type="button"
                onClick={() => switchStockMode("correct")}
                className={`flex-1 rounded-[10px] px-3 py-2 text-[13.5px] transition border ${stockMode === "correct"
                  ? "bg-header text-[#F6F1E7] border-header font-semibold"
                  : "bg-page text-ink border-line font-medium"
                  }`}
              >
                বিদ্যমান মাছ সংশোধন করুন
              </button>
            </div>

            <form onSubmit={handleStockSubmit} className="flex flex-col gap-2.5">
              {stockMode === "correct" ? (
                <select
                  className={INPUT_CLS}
                  value={stockForm.fish_id}
                  onChange={(e) => handlePickExistingFish(e.target.value)}
                  required
                >
                  <option value="" disabled>মাছ বাছাই করুন</option>
                  {stockList.map((f) => (
                    <option key={f.fish_id} value={f.fish_id}>
                      {f.name_bn} {f.listed ? "" : "(unlisted)"}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className={INPUT_CLS}
                  placeholder="fish_id - বাংলিশ নাম (e.g. ilish)"
                  value={stockForm.banglish_tag}
                  onChange={(e) => setStockForm({ ...stockForm, banglish_tag: e.target.value })}
                  required
                />
              )}
              <input
                className={INPUT_CLS}
                placeholder="নাম (বাংলা)"
                value={stockForm.name_bn}
                onChange={(e) => setStockForm({ ...stockForm, name_bn: e.target.value })}
                required
              />
              <input
                className={INPUT_CLS}
                placeholder="বানান (কমা দিয়ে আলাদা) — elish, illish, hilsha"
                value={stockForm.name_variants}
                onChange={(e) => setStockForm({ ...stockForm, name_variants: e.target.value })}
              />
              <div className="grid grid-cols-2 gap-2.5">
                <input
                  className={INPUT_CLS}
                  placeholder="দাম (প্রতি কেজি)"
                  type="number"
                  value={stockForm.price_per_kg}
                  onChange={(e) => setStockForm({ ...stockForm, price_per_kg: e.target.value })}
                  required
                />
                <input
                  className={INPUT_CLS}
                  placeholder="মজুত (কেজি)"
                  type="number"
                  value={stockForm.stock_kg}
                  onChange={(e) => setStockForm({ ...stockForm, stock_kg: e.target.value })}
                  required
                />
              </div>
              <label className="inline-flex items-center gap-2 text-[14px] text-ink font-medium cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={stockForm.listed}
                  onChange={(e) => setStockForm({ ...stockForm, listed: e.target.checked })}
                  className="accent-accent w-4 h-4"
                />
                Listed
              </label>
              <button
                type="submit"
                className="w-full bg-accent text-[#F3F8F9] border-none rounded-xl py-2.5 font-semibold text-[14.5px] hover:opacity-95 transition"
              >
                Save
              </button>
            </form>
            {stockMsg && (
              <p className="m-0 text-[13.5px] font-medium text-header bg-[#E1EFF4] border border-line rounded-lg px-3 py-2">
                {stockMsg}
              </p>
            )}
          </section>

          {/* Fish Photos */}
          <section className="bg-white border border-line rounded-2xl p-4 flex flex-col gap-3.5">
            <h3 className="text-[16px] font-semibold text-ink m-0">
              Fish photos <span className="text-[13px] font-normal text-muted">(replaces old set, max 5)</span>
            </h3>
            <form onSubmit={handleImageUpload} className="flex flex-col gap-2.5">
              <select
                className={INPUT_CLS}
                value={imageFishId}
                onChange={(e) => setImageFishId(e.target.value)}
                required
              >
                <option value="" disabled>মাছ বাছাই করুন</option>
                {stockList.map((f) => (
                  <option key={f.fish_id} value={f.fish_id}>
                    {f.name_bn}
                  </option>
                ))}
              </select>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                onChange={(e) => setImageFiles(Array.from(e.target.files))}
                className="w-full text-[13.5px] text-ink file:mr-3 file:py-2 file:px-3.5 file:rounded-lg file:border file:border-accent file:bg-page file:text-header file:font-semibold file:cursor-pointer"
              />
              <button
                type="submit"
                className="w-full bg-page border-[1.5px] border-accent text-header rounded-xl py-2.5 font-semibold text-[14px] hover:bg-[#DCE9ED] transition"
              >
                Upload photos
              </button>
            </form>
            {imageMsg && (
              <p className="m-0 text-[13.5px] font-medium text-header bg-[#E1EFF4] border border-line rounded-lg px-3 py-2">
                {imageMsg}
              </p>
            )}
            {imageUrls.length > 0 && (
              <div className="flex gap-2 flex-wrap">
                {imageUrls.map((url, i) => (
                  <img
                    key={i}
                    src={url}
                    alt=""
                    className="w-20 h-20 object-cover rounded-[10px] border border-line"
                  />
                ))}
              </div>
            )}
          </section>
        </main>
      </div>
    </div>
  );
}