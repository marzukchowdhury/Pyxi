// The dinner cards (DiningCard.tsx), the parts that are words and sums: what was gone through,
// what a dish looks like when nobody photographed it, the times a table can be asked for, and
// what Pyxi is asked when they want one.
import type { DiningCard, DiningPlace } from "../shared/protocol";

/** At most three places, each with a name and either dishes or the plain word that there are none. */
export function tidyDining(card: DiningCard): DiningPlace[] {
  return (Array.isArray(card.items) ? card.items : []).filter((p) => p && p.id && p.name?.trim() && ((p.dishes?.length ?? 0) > 0 || p.no_menu)).slice(0, 3);
}

/** "165 places, 6 menus read", with only the parts there are. */
export function goneThrough(card: Pick<DiningCard, "looked" | "menus" | "near">): string {
  const parts = [card.looked && card.looked > 1 ? `${card.looked} places` : "", card.menus && card.menus > 0 ? `${card.menus} ${card.menus === 1 ? "menu" : "menus"} read` : ""].filter(Boolean);
  return [card.near ? `Around ${card.near}` : "", parts.join(", ")].filter(Boolean).join(" · ");
}

export type DishArt = "noodles" | "sushi" | "bowl" | "skewer" | "cutlet" | "pizza" | "burger" | "taco" | "soup" | "greens" | "sweet" | "plate";
const ART: [DishArt, RegExp][] = [
  ["sweet", /cake|ice cream|mochi|pudding|tiramisu|cheesecake|brownie|pancake|waffle|dessert/i],
  ["noodles", /ramen|udon|soba|noodle|pasta|spaghetti|linguine|pho\b|pad thai|yakisoba|laksa|chow mein|fettucc/i],
  ["sushi", /sushi|sashimi|nigiri|\brolls?\b|maki|oshi|aburi/i],
  ["pizza", /pizza|margherita|flatbread/i],
  ["burger", /burger|sandwich|\bbun\b|\bsub\b|bao/i],
  ["taco", /taco|burrito|quesadilla|wrap|shawarma|gyro/i],
  ["skewer", /skewer|kushi|yakitori|tsukune|kebab|kabob|satay/i],
  ["cutlet", /katsu|cutlet|tempura|karaage|fried|schnitzel|gyoza|dumpling|wings/i],
  ["soup", /soup|chowder|stew|broth|hot ?pot/i],
  ["greens", /salad|greens|vegetable|edamame/i],
  ["bowl", /bowl|\bdon\b|donburi|chirashi|curry|rice|biryani|bibimbap|risotto/i],
];

/** The drawing that stands in for a dish with no photo of its own. */
export function dishArt(name: string): DishArt {
  return ART.find(([, re]) => re.test(name))?.[0] ?? "plate";
}

/** The meal against the budget: each dish's share of it in percent, and what is left in words. */
export function mealFit(place: DiningPlace, budget: number | undefined): { parts: number[]; left: string } | null {
  if (!budget || budget <= 0 || !place.amount) return null;
  const amounts = (place.dishes ?? []).map((d) => Number(/\d+(?:[.,]\d+)?/.exec(d.price ?? "")?.[0]?.replace(",", ".") ?? 0));
  const sign = /^[^\d]*/.exec(place.total ?? "")?.[0] ?? "$";
  const left = budget - place.amount;
  if (left < 0) return null; // never sent like that: a wrong bar is worse than none
  return { parts: amounts.map((a) => Math.min(100, (100 * a) / budget)), left: left < 0.5 ? "all of it" : `${sign}${left.toFixed(2).replace(/\.00$/, "")} left` };
}

/** Five times to ask for, half an hour apart around the one they want, none already gone. */
export function tableTimes(at: string, now: Date): string[] {
  const want = new Date(at);
  if (Number.isNaN(want.getTime())) return [];
  want.setMinutes(Math.round(want.getMinutes() / 30) * 30, 0, 0);
  const first = new Date(want);
  first.setMinutes(first.getMinutes() - 60);
  while (first.getTime() < now.getTime() + 20 * 60_000) first.setMinutes(first.getMinutes() + 30);
  return Array.from({ length: 5 }, (_, i) => new Date(first.getTime() + i * 30 * 60_000)).filter((d) => d.getDate() === want.getDate()).map(clock);
}

export function clock(d: Date): string {
  const h = d.getHours();
  return `${h % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`;
}

/** What Pyxi is asked: the brain's own booking takes it from there, and asks before the last press. */
export function tableAsk(place: Pick<DiningPlace, "name" | "address">, near: string | undefined, people: number, day: string, time: string): string {
  const where = [place.name, place.address || near].filter(Boolean).join(", ");
  return `Book a table at ${where}, for ${people === 1 ? "1 person" : `${people} people`}, ${day} at ${time}.`;
}
