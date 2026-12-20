# LoopWheeGo — Frontend

> **Source available for reference.** You can use the hosted app and build
> your own implementation of its ideas. Reusing new LoopWheeGo code requires
> written permission. See the [central license](https://github.com/Vulcanite/loopwheego/blob/main/LICENSE)
> and [component notice](LICENSE). [Earlier MIT grants](MIT-NOTICE.txt) remain in effect.

Next.js + TypeScript frontend for LoopWheeGo, a walking and cycling route planner for Singapore. It renders closed-loop and A-to-B routes on a MapLibre/MapTiler map, proxies API requests to FastAPI, and supports POI discovery, variant picking, and GPX export. The map bounds, hawker-centre categories, and "Singapore only" GPS gate are intentional — this app is not a worldwide router.

## Tech Stack

- **Next.js 16** + **React 19** + TypeScript
- **MapLibre GL JS** — map rendering
- **shadcn/ui** + Tailwind CSS — UI components
- **Axios** — HTTP client

## Prerequisites

- Node.js 20.9+
- A [MapTiler](https://www.maptiler.com/) API key
- LoopWheeGo backend running (see backend README)

## Setup

```bash
npm install
```

Create a `.env` file in this directory:

```env
NEXT_PUBLIC_MAPTILER_KEY=your_maptiler_key_here
BACKEND_API_BASE_URL=http://localhost:8000
API_PROXY_SECRET=use_the_same_secret_as_fastapi
```

## Development

```bash
npm run dev
```

Runs on `http://localhost:3000` by default.

## Checks

```bash
npx tsc --noEmit
npm run lint
npm run build
```

## Build

```bash
npm run build
npm run start
```

## Environment Variables

| Variable | Description |
|---|---|
| `NEXT_PUBLIC_MAPTILER_KEY` | Browser-visible MapTiler key. Restrict it by domain in MapTiler. |
| `BACKEND_API_BASE_URL` | FastAPI base URL, used only by Next.js route handlers. |
| `API_PROXY_SECRET` | Shared secret sent from Next.js to FastAPI. Must match backend. |

## Features

- **Loop routing** — generate circular routes by target distance
- **A-to-B routing** — point-to-point with alternative variants
- **Route variants** — pick from up to 3 generated options
- **Explorer POIs** — preview cached regional places and rank route-specific POIs
- **Waypoint injection** — reroute through a selected POI, up to the backend waypoint limit
- **GPX export** — download route with POI waypoints for Strava, Garmin, etc.
- **Dark / light theme** — persisted via localStorage
