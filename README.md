# Fish Fello Smart Order Assistant

CSE Industrial Training project: a small **Bangla + English** chat assistant for Fish Fello, a fish selling shop in Chittagong.



## Project features

- Answer what fish is in the **demo** stock list, with listed prices.
- Answer delivery / freshness / loyalty questions only from approved (or labeled demo) documents, with citations.
- Help draft an order request, then **pause for staff approval**. The assistant must never confirm an order on its own.
- Look up **synthetic** demo order status.

## Run the local API

After `uv sync`, make sure the project `.env` has a valid `MODEL_API_KEY`. From the project folder, start the API with:

```powershell
uv run uvicorn fish_fello.api:app --app-dir src --reload
```

Open `http://127.0.0.1:8000/docs` to try the endpoints in the browser. The API uses the same local SQLite checkpoint file under `.checkpoints/` as the notebook graph.

### Chat endpoint

`POST /chat` accepts a conversation ID and message. Conversation IDs let later turns continue the same graph thread.

```json
{
  "conversation_id": "demo-chat-001",
  "message": "What fish are listed?"
}
```

If an order request is prepared, the response has `status: "needs_staff_review"` and a review payload. It is not an order confirmation.

### Staff review endpoint

`POST /staff/review/{conversation_id}` resumes a paused conversation:

```json
{
  "decision": "approve",
  "staff_note": "Fictional classroom review"
}
```

Use `reject` to reject the demo request. Approval records a staff decision only; staff must separately confirm actual stock and delivery. The API is a local classroom demo and does not implement staff authentication. Keep it bound to localhost and use fictional data only.

## Setup

1. Python 3.12 and `uv` (already used in this folder).
2. Copy environment variables:

   ```text
   copy .env.example .env
   ```

   Then put your Google AI Studio (Gemini) key in `MODEL_API_KEY`. Set `FISH_FELLO_PRIMARY_MODEL=gemini-3.1-flash-lite`. Do not share that file.

3. Packages are managed with `uv`. If you clone this later: `uv sync`.
4. Notebook kernel: open `notebooks/01_project_walkthrough.ipynb` and select **Python (fish-fello)**.

## Retrieval choice

Document search will stay **simple and local** (files under `data/knowledge`). We will not use Qdrant in this project, even if those packages are listed in `pyproject.toml` from an earlier `uv add`.

## Safety rules

- Fictional customers and mock stock only.
- Never hardcode API keys in Python files.
- The assistant may **prepare** an order request; staff must approve before anything is treated as confirmed.

##  React demo UI

The React screen talks to the local FastAPI server. It includes customer chat, a small form for preparing a request for staff review, and a staff page to list and approve/reject pending requests. The form sends the API's structured tool request behind the scenes; customers do not enter JSON. The frontend contains no model API key.

1. Start the FastAPI server in one PowerShell window using the command above.
2. In a second PowerShell window, install the frontend packages once and start Vite:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

3. Open the local URL printed by Vite, usually `http://127.0.0.1:5173`.
4. In Customer chat, ask about demo fish or use **Prepare an order request for staff**. Switch to Staff review to view pending requests and approve or reject them.

Keep both local servers running while you use the UI. The staff page is for classroom demonstration and does not authenticate staff users.
