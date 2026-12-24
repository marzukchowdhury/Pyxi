// The product cards (ProductsCard.tsx), the parts that are words: what was looked through, how
// many people rated a thing, and the card as it can be trusted.
import type { Product, ProductsCard } from "../shared/protocol";
import { webLink } from "./answerCardText";

/** "From 167 products and 6 reviews", with only the parts there are. */
export function lookedLine(card: Pick<ProductsCard, "looked" | "reviews">): string {
  const parts = [
    card.looked && card.looked > 1 ? `${card.looked.toLocaleString("en")} products` : "",
    card.reviews && card.reviews > 0 ? (card.reviews === 1 ? "1 review page" : `${card.reviews} review pages`) : "",
  ].filter(Boolean);
  return parts.length ? `Picked from ${parts.join(" and ")}` : "Press one to open its page";
}

/** "8.9k ratings". */
export function countWords(n: number | undefined): string {
  if (!n || n < 1 || !Number.isFinite(n)) return "";
  if (n === 1) return "1 rating";
  return `${n < 1000 ? Math.round(n) : n < 100_000 ? `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k` : `${Math.round(n / 1000)}k`} ratings`;
}

/** At most three, each with a name, a price and a real web address to open. */
export function tidyProducts(card: ProductsCard): Product[] {
  return (Array.isArray(card.items) ? card.items : []).filter((p) => p && p.id && p.name?.trim() && p.price?.trim() && webLink(p.url)).slice(0, 3);
}
