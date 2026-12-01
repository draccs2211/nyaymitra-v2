# Home page images

The home page (`src/pages/Landing.tsx`) shows these files if they exist. A missing
file simply hides its slot, so the page always looks finished.

| File | Where it appears | Suggested size |
|---|---|---|
| `product-workspace.png` | "One screen for the whole matter": the product screenshot with markers 1–3 | 1440 × 1300, PNG (already here: the real app with sample data) |
| `law-library.jpg` | Full-width band behind the line "If NyayMitra cannot find a section…" | 2400 × 1200 or wider, JPG, under 400 KB |
| `law-books.jpg` | Behind the closing "Ready when your firm is." section | 2400 × 1200 or wider, JPG, under 400 KB |
| `law-gavel-book.jpg` | Behind "Built for how law firms are held accountable" (safeguards), shown in the brand green (duotone) | 2400 × 1600, grayscale JPG, under 400 KB |

Notes
- Both law images sit under a dark green overlay, so darker, calm photos work best
  (shelves of law reports, bound statutes, a reading room). Keep important detail
  on the right; the text sits on the left.
- Use only images you have the rights to. Photos of identifiable people, or of
  court buildings, may need permission.
- If you retake the product screenshot, keep the facts, sources and draft panels in
  the same places, or move the markers (`MARKERS` in `Landing.tsx`, in percent).
