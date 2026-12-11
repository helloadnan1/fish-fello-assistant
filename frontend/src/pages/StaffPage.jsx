import { useEffect, useState } from "react";
import { getStaffKey, setStaffKey, fetchPendingReviews, fetchNotificationCount, decideReview, updateStock, uploadFishImages } from "../lib/api.js";

export default function StaffPage() {
  const [key, setKey] = useState(getStaffKey());
  const [keyInput, setKeyInput] = useState("");
  const [reviews, setReviews] = useState([]);
  const [count, setCount] = useState(0);
  const [error, setError] = useState("");
  const [stockForm, setStockForm] = useState({ fish_id: "", name_bn: "", name_en: "", price_per_kg: "", stock_kg: "", listed: true });
  const [stockMsg, setStockMsg] = useState("");
  const [imageFishId, setImageFishId] = useState("");
  const [imageFiles, setImageFiles] = useState([]);
  const [imageMsg, setImageMsg] = useState("");
  const [imageUrls, setImageUrls] = useState([]);

  function saveKey() {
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

  useEffect(() => {
    if (!key) return;
    loadReviews();
    const poll = setInterval(async () => {
      try {
        setCount((await fetchNotificationCount()).pending_reviews);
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

  async function handleStockSubmit(e) {
    e.preventDefault();
    try {
      const res = await updateStock([
        {
          fish_id: stockForm.fish_id,
          name_bn: stockForm.name_bn,
          name_en: stockForm.name_en || null,
          price_per_kg: Number(stockForm.price_per_kg),
          stock_kg: Number(stockForm.stock_kg),
          listed: stockForm.listed,
        },
      ]);
      setStockMsg(res.created.length ? `নতুন যোগ হয়েছে: ${res.created.join(", ")}` : `আপডেট হয়েছে: ${res.updated.join(", ")}`);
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
      <div style={{ maxWidth: 360, margin: "80px auto", fontFamily: "sans-serif" }}>
        <h2>Staff Login</h2>
        <input type="password" placeholder="Staff key" value={keyInput} onChange={(e) => setKeyInput(e.target.value)} style={{ width: "100%", padding: 10, marginBottom: 10 }} />
        <button onClick={saveKey} style={{ width: "100%", padding: 10 }}>Enter</button>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: 720, margin: "0 auto", padding: 20, fontFamily: "sans-serif" }}>
      <h2>
        Staff Dashboard{" "}
        {count > 0 && <span style={{ background: "#C0392B", color: "#fff", borderRadius: 999, padding: "2px 10px", fontSize: 14 }}>{count}</span>}
      </h2>

      {error && <p style={{ color: "red" }}>{error}</p>}

      <section>
        <h3>Pending reviews</h3>
        {reviews.length === 0 && <p>No pending reviews.</p>}
        {reviews.map((r) => (
          <div key={r.conversation_id} style={{ border: "1px solid #ccc", borderRadius: 8, padding: 12, marginBottom: 10 }}>
            <div><strong>{r.request.order_id}</strong> — {r.request.area}</div>
            <ul>
              {(r.request.items || []).map((item, i) => (
                <li key={i}>{item.fish_id}: {item.quantity_kg} kg</li>
              ))}
            </ul>
            {r.request.customer_note && <div>Note: {r.request.customer_note}</div>}
            <button onClick={() => handleDecision(r.conversation_id, "approve")} style={{ marginRight: 8 }}>Approve</button>
            <button onClick={() => handleDecision(r.conversation_id, "reject")}>Reject</button>
          </div>
        ))}
      </section>

      <section>
        <h3>Update stock / add fish</h3>
        <form onSubmit={handleStockSubmit} style={{ display: "flex", flexDirection: "column", gap: 8, maxWidth: 360 }}>
          <input placeholder="fish_id" value={stockForm.fish_id} onChange={(e) => setStockForm({ ...stockForm, fish_id: e.target.value })} required />
          <input placeholder="name_bn" value={stockForm.name_bn} onChange={(e) => setStockForm({ ...stockForm, name_bn: e.target.value })} required />
          <input placeholder="name_en (optional)" value={stockForm.name_en} onChange={(e) => setStockForm({ ...stockForm, name_en: e.target.value })} />
          <input placeholder="price_per_kg" type="number" value={stockForm.price_per_kg} onChange={(e) => setStockForm({ ...stockForm, price_per_kg: e.target.value })} required />
          <input placeholder="stock_kg" type="number" value={stockForm.stock_kg} onChange={(e) => setStockForm({ ...stockForm, stock_kg: e.target.value })} required />
          <label><input type="checkbox" checked={stockForm.listed} onChange={(e) => setStockForm({ ...stockForm, listed: e.target.checked })} /> Listed</label>
          <button type="submit">Save</button>
        </form>
        {stockMsg && <p>{stockMsg}</p>}
      </section>

      <section>
        <h3>Fish photos (replaces old set, max 5)</h3>
        <form onSubmit={handleImageUpload} style={{ display: "flex", flexDirection: "column", gap: 8, maxWidth: 360 }}>
          <input
            placeholder="fish_id (e.g. ilish)"
            value={imageFishId}
            onChange={(e) => setImageFishId(e.target.value)}
            required
          />
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            multiple
            onChange={(e) => setImageFiles(Array.from(e.target.files))}
          />
          <button type="submit">Upload photos</button>
        </form>
        {imageMsg && <p>{imageMsg}</p>}
        {imageUrls.length > 0 && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
            {imageUrls.map((url, i) => (
              <img key={i} src={url} alt="" style={{ width: 80, height: 80, objectFit: "cover", borderRadius: 6 }} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}