wants_gps_map: true
---
COMPLETE N-DAY TRAVEL ITINERARY & SAFE-STAY GUIDE (Zero Hallucinations — 100% Real-World Places & Hotels):
Design a practical, geographically logical Day-by-Day travel itinerary covering iconic landmarks, hidden local gems, dining areas, and transport across the requested number of days (`Day 1`, `Day 2`, ..., `Day N`) so travelers can actually follow this exact route!
STRICT FACTUAL RULES:
- Use ONLY 100% real-world attractions, neighborhoods, and well-known, established real hotels in the SAFEST, most tourist-friendly central neighborhoods (ZERO invented hotel names, ZERO fabricated distances or fake landmarks).
- Order stops geographically by day (`"day": 1`, `"day": 2`, ...) so backtracking is minimized.
- For EVERY scene include accurate real-world GPS coordinates + day + transport in:
  `location: {"day": 1, "name": "Exact Attraction Name", "subtitle": "Day 1 • Morning/Afternoon/Evening hook", "transport": "e.g. Metro / Walk / Cab", "lat": <float>, "lon": <float>}`
- Also include a top-level `"recommended_hotels"` array in the JSON with 3 REAL, well-known, established hotels in the safest tourist areas (1 Budget/Boutique, 1 Mid-Range, 1 Luxury):
  `[{"tier": "Luxury", "name": "Real Hotel Name", "neighborhood": "Safe Central Area", "why_safe": "Well-lit, central, near metro/attractions"}]`
