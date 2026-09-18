# LoopWheeGo growth roadmap

Singapore is the product, not a placeholder. The items below are the next layer after the current planner is solid — each one is a real product change, not a cleanup.

## Region abstraction

`isWithinSingaporeBounds`, `SG_CENTER`, the places cache, and the OSRM extract are all hardcoded for one city. Lifting them into a per-region config (bounds, seed places, hawker-style categories, extract URL) is what makes a second city a data file instead of a fork. Until that exists, every "we will be bringing it to other regions" line in the UI is a promise the code cannot keep.

## Elevation-aware scoring

`setup-elevation.sh` and OpenTopoData are already in the backend stack, and route responses can carry `elevation_gain_m`. The generator still scores loops on distance error, overlap, and angular spread only. Feeding elevation into the ranker would let Fitness prefer flat vs hilly without a new routing engine, and it would finally use data we already pay to host.

## Shareable route links

A generated loop currently lives in React state. A URL that encodes start, mode, distance, and waypoints would make "try this walk" a link instead of a screenshot, and it is the cheapest way to turn a personal tool into something people send each other. It also gives the backend a stable identity for a route before any account system exists.

## Strava OAuth push

GPX download works, but the last mile is still "save a file, open another app, import." A Strava OAuth push would use the same GPX payload and remove that step for the users this app is actually for — people who already log walks and rides. Keep download as the fallback so the app does not depend on a third-party login.

## Surface and lighting preference

OSM already tags `surface`, `lit`, and path type. Night runs in Singapore are a real use case (heat, traffic, park closing times), and preferring lit, paved paths is a filter the scorer can apply the same way it already penalizes overlap. This is the kind of local knowledge that makes a Singapore-only planner better than a generic worldwide one.
