# Fish Fello : Order & Customer Assistant

**Fish Fello** is an AI-powered customer chat, order intake and staff operations platform built for a fresh-fish business in Chittagong, Bangladesh. It helps customers check live fish prices, view fresh fish photos, ask questions and queries in Bangla or Banglish and submit order requests while giving staff a unified dashboard to review orders, manage inventory and upload fish photos.

**🔗 Live demo:**
- Customer chat: https://fish-fello-assistant.vercel.app

---

## Business Problems & Solutions

| Business Problem | Fish Fello Solution |
| --- | --- |
| **Repetitive customer inquiries** about daily fish availability, prices, freshness and delivery charges overwhelm staff on Messenger/WhatsApp. | An automated conversational assistant answers greetings, live fish prices, freshness and delivery policies 24/7 in Bangla and Banglish. |
| **Out-of-stock or unverified promises** cause order disputes when staff haven't confirmed live catch quantities. | The assistant only quotes fish currently in stock (`stock_kg > 0`), hides stock quantities and routes every order through a mandatory **Staff Review** step before confirmation. |
| **Manual order tracking & payment verification** across chat threads is error-prone. | Customers submit structured orders with area-based delivery charges and bKash transaction IDs, receiving a unique Order ID (`FF-<id>`) to track approval or rejection later. |
| **Customers want to see the actual fish** before ordering. | Staff upload fresh fish photos directly from the dashboard and customers can see full-width images right inside the chat with a mobile-friendly lightbox preview. |

---

## Features

### Customer Experience
- **Multilingual Chat**: Understands Bangla and Banglish greetings, fish queries, freshness questions, order process and delivery inquiries.
- **Live Price & Photo Replies**: Shows fish name and per-kg price for available fish along with full-width catch photos and a tap-to-zoom lightbox modal; clearly informs customers when a fish is out of stock or unavailable.
- **Grounded Knowledge Answers**: Uses retrieved approved policy documents to generate natural and conversational replies.
- **Contextual Chat Memory**: Resolves short follow-up questions using a small, structured context scoped to the current conversation, without saving a browser-side transcript.
- **Internal Memory Management**: Conversation context and retention are managed by application code; no memory controls are shown in the customer chat.
- **Guided Order Form**: Includes dynamic fish selection, quantity calculation, an area-based delivery charge dropdown, bKash payment instructions, and a total payable amount display.
- **Order ID & Status Lookup**: Displays a unique Order ID (`FF-<id>`) upon submission so customers can check whether their order is pending, approved or rejected directly in chat.
- **Spam & Rate-Limit Protection**: Typing indicator during generation and per-minute rate limiting to protect API usage.

Conversation context is isolated by a random browser conversation ID. The browser stores only that ID and allow-listed context labels (language, topic, and fish IDs), not the message transcript. Each chat turn's temporary graph checkpoint is deleted after the response, and the remaining context lifecycle is enforced internally.

### Staff Dashboard
- **Pending Order Reviews**: Real-time polling of `pending_review` orders from PostgreSQL with item breakdown, total price, bKash transaction ID and one-click **Approve** / **Reject** actions (automatically decrementing stock on approval).
- **Stock Management**: Add new fish or update existing prices, stock levels, name variants and listing status.
- **Fish Photo Uploads**: Upload up to 5 photos per fish to Supabase Storage.

---

## Tech Stack, Tools & Technologies

- **Frontend**: React 19, React Router, Vite, Tailwind CSS v4 (`@tailwindcss/vite`)
- **Backend**: Python, FastAPI, Pydantic, Uvicorn
- **AI & Orchestration**: LangGraph, LangChain, Google Gemini API (`langchain-google-genai`)
- **Database & Storage**: PostgreSQL (Supabase), Supabase Storage (`fish-images`)
- **Observability & Guardrails**: LangSmith, custom input/output validation, PII redaction, and sliding-window rate limiting
