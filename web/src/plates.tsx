// Every dish is drawn on a steel plate. One drawing per kind of food, recoloured per dish.
import type { ReactNode } from "react";

const dosa = (filling: string) => (
  <>
    <path d="M22 66C28 50 66 28 80 34c7 4 6 11 1 14C66 62 38 78 27 75c-6-1-7-5-5-9z" fill="#E2A03C" />
    <path d="M25 68C38 54 66 38 81 40" stroke="#A85C14" strokeWidth="2.4" fill="none" />
    <path d="M38 64l7-4M54 55l8-4M44 70l6-3M66 47l6-3" stroke="#A85C14" strokeWidth="3" strokeLinecap="round" />
    <circle cx="34" cy="34" r="9" fill="#fff" />
    <circle cx="34" cy="34" r="7" fill={filling} />
  </>
);

const leaves = <path d="M36 58q5 6 3 9M64 60q-4 4-1 9M50 30q4 4 0 7" stroke="#2E7D3A" strokeWidth="4" fill="none" strokeLinecap="round" />;

const cubes = (
  <g fill="#FFF3D6" stroke="#E6C48A" strokeWidth="1.6">
    <rect x="34" y="36" width="13" height="13" rx="2.5" transform="rotate(-14 40 42)" />
    <rect x="53" y="38" width="13" height="13" rx="2.5" transform="rotate(18 60 44)" />
    <rect x="43" y="55" width="13" height="13" rx="2.5" transform="rotate(6 50 61)" />
  </g>
);

const chunks = (colour: string) => (
  <g fill={colour}>
    <path d="M32 42c2-8 14-9 16-2s-3 12-9 11-9-4-7-9z" />
    <path d="M54 40c5-6 15-1 14 6s-9 9-13 5-4-8-1-11z" />
    <path d="M40 60c4-5 15-5 17 1s-5 11-11 10-9-6-6-11z" />
  </g>
);

const prawns = (
  <g fill="none" stroke="#F4A27C" strokeWidth="7" strokeLinecap="round">
    <path d="M34 48c0-9 12-12 15-4" />
    <path d="M56 50c-2-9 10-13 14-6" />
    <path d="M42 66c0-9 13-11 16-3" />
  </g>
);

const curry = (sauce: string, pieces: ReactNode) => (
  <>
    <circle cx="50" cy="50" r="28" fill={sauce} />
    {pieces}
    {leaves}
  </>
);

const grains = (base: string, grain: string, bits: string, top?: ReactNode) => (
  <>
    <circle cx="50" cy="50" r="28" fill={base} />
    <path d="M34 46l7 3M46 34l3 7M60 40l-6 4M42 60l8-2M60 60l5-6M52 50l7 2M36 54l3 5M66 48l3 4M50 68l5-3" stroke={grain} strokeWidth="3" strokeLinecap="round" />
    <g fill={bits}>
      <circle cx="42" cy="42" r="2.6" />
      <circle cx="58" cy="66" r="2.6" />
      <circle cx="64" cy="36" r="2.6" />
      <circle cx="36" cy="66" r="2.6" />
    </g>
    {top}
  </>
);

const balls = (syrup: string, ball: string, shine: string) => (
  <>
    <circle cx="50" cy="50" r="28" fill={syrup} />
    <g fill={ball}>
      <circle cx="41" cy="43" r="11" />
      <circle cx="62" cy="50" r="11" />
      <circle cx="45" cy="64" r="10" />
    </g>
    <g fill={shine}>
      <circle cx="38" cy="39" r="3" />
      <circle cx="59" cy="46" r="3" />
      <circle cx="42" cy="60" r="3" />
    </g>
  </>
);

const idli = (
  <>
    <g fill="#fff" stroke="#D5D2C4" strokeWidth="2">
      <ellipse cx="38" cy="42" rx="15" ry="13" />
      <ellipse cx="62" cy="42" rx="15" ry="13" />
      <ellipse cx="50" cy="62" rx="15" ry="13" />
    </g>
    <path d="M46 60l5 3M36 40l4 2M62 40l3 3" stroke="#2E7D3A" strokeWidth="2.4" strokeLinecap="round" />
  </>
);

const vada = (
  <g fill="none" stroke="#B8722A" strokeWidth="10">
    <circle cx="38" cy="42" r="9" />
    <circle cx="62" cy="44" r="9" />
    <circle cx="49" cy="63" r="9" />
  </g>
);

const noodles = (
  <>
    <circle cx="50" cy="50" r="27" fill="#E9B95C" />
    <path d="M28 46c10-10 16 8 24-2s14 0 20-2M30 56c8-8 14 8 22 0s12 2 18-2M34 66c8-6 12 4 18-2s8 0 12-2M36 36c8-6 12 4 20-2" stroke="#B9812A" strokeWidth="3" fill="none" strokeLinecap="round" />
    <path d="M42 40l8 4M58 62l-7-4M62 44l-3 8" stroke="#2E8B45" strokeWidth="4" strokeLinecap="round" />
    <path d="M36 52l6 5M54 34l6 3" stroke="#D2501E" strokeWidth="4" strokeLinecap="round" />
  </>
);

const bun = (filling: string) => (
  <>
    <path d="M24 52c0-20 52-20 52 0z" fill="#D9923B" />
    <path d="M24 56h52v5c0 12-52 12-52 0z" fill="#E8B068" />
    <path d="M23 52h54l-5 6-7-3-8 4-7-4-8 4-7-4-7 3z" fill={filling} />
    <path d="M38 42l4-2M50 40h4M60 43l4 1" stroke="#FBE3B8" strokeWidth="2.4" strokeLinecap="round" />
  </>
);

const flatbread = (
  <>
    <circle cx="46" cy="52" r="26" fill="#E3B36A" />
    <g fill="#B87B2E">
      <circle cx="36" cy="44" r="3.4" />
      <circle cx="52" cy="58" r="4" />
      <circle cx="40" cy="64" r="2.6" />
      <circle cx="54" cy="40" r="2.6" />
    </g>
    <circle cx="70" cy="36" r="10" fill="#fff" />
    <circle cx="70" cy="36" r="8" fill="#C4501B" />
  </>
);

const salad = (pieces: ReactNode) => (
  <>
    <circle cx="50" cy="50" r="28" fill="#7DB65B" />
    <path d="M32 40q10-10 16 2-10 8-16-2zM54 36q12-6 14 6-10 6-14-6zM34 60q8-8 16 0-6 10-16 0zM56 62q8-10 14 0-6 8-14 0z" fill="#3E8E41" />
    {pieces}
    <circle cx="52" cy="34" r="4" fill="#C8321E" />
    <circle cx="66" cy="54" r="4" fill="#C8321E" />
  </>
);

const puris = (
  <>
    <g fill="#E0A448" stroke="#B0752A" strokeWidth="2">
      <circle cx="38" cy="40" r="11" />
      <circle cx="62" cy="40" r="11" />
      <circle cx="50" cy="62" r="11" />
    </g>
    <g fill="#3E7D34">
      <circle cx="38" cy="39" r="5" />
      <circle cx="62" cy="39" r="5" />
      <circle cx="50" cy="61" r="5" />
    </g>
  </>
);

const fish = (
  <>
    <path d="M24 50c10-16 32-18 44-2l10-9v24l-10-9c-12 14-34 12-44-4z" fill="#C5651F" />
    <path d="M40 42l6 16M50 40l6 18M60 44l3 10" stroke="#7E3A0E" strokeWidth="3" strokeLinecap="round" />
    <circle cx="33" cy="48" r="2.4" fill="#fff" />
    <path d="M30 70a9 9 0 0 1 16 0z" fill="#F3D94C" stroke="#fff" strokeWidth="1.6" />
  </>
);

const roll = (
  <g transform="rotate(-32 50 50)">
    <rect x="22" y="40" width="56" height="21" rx="10" fill="#E5B66E" />
    <path d="M22 50a10 10.5 0 0 1 20 0 10 10.5 0 0 1-20 0z" fill="#B5461A" />
    <path d="M27 48l5 3M34 53l4-4" stroke="#6FAE4B" strokeWidth="3" strokeLinecap="round" />
    <path d="M52 44l7 2M62 52l7 2" stroke="#B87B2E" strokeWidth="3" strokeLinecap="round" />
  </g>
);

const slabs = (body: string, top: string, dots: string) => (
  <>
    <g fill={body}>
      <rect x="28" y="34" width="24" height="20" rx="3" transform="rotate(-10 40 44)" />
      <rect x="48" y="48" width="24" height="20" rx="3" transform="rotate(8 60 58)" />
    </g>
    <g fill={top}>
      <rect x="29" y="33" width="24" height="8" rx="3" transform="rotate(-10 40 44)" />
      <rect x="48" y="47" width="24" height="8" rx="3" transform="rotate(8 60 58)" />
    </g>
    <g fill={dots}>
      <circle cx="37" cy="47" r="2.2" />
      <circle cx="45" cy="46" r="2.2" />
      <circle cx="55" cy="61" r="2.2" />
      <circle cx="64" cy="62" r="2.2" />
    </g>
  </>
);

const thali = (
  <>
    <circle cx="50" cy="55" r="13" fill="#fff" stroke="#D5D2C4" strokeWidth="1.6" />
    {[["#E0A12C", 32, 40], ["#C8481C", 50, 30], ["#5B9A44", 68, 40], ["#F4E3BE", 71, 60], ["#8A3B12", 29, 60]].map(([colour, x, y]) => (
      <g key={String(colour)}>
        <circle cx={x} cy={y} r="8.5" fill="#fff" />
        <circle cx={x} cy={y} r="7" fill={String(colour)} />
      </g>
    ))}
  </>
);

const egg = (
  <g>
    <ellipse cx="50" cy="48" rx="13" ry="10" fill="#fff" />
    <circle cx="50" cy="48" r="5" fill="#F2B01E" />
  </g>
);

// First match wins, so special names come before general ones.
const FOOD: [RegExp, ReactNode][] = [
  [/dosa/i, dosa("#C4501B")],
  [/idli/i, idli],
  [/medu vada/i, vada],
  [/noodles/i, noodles],
  [/egg (fried rice|biryani)/i, grains("#E9A23B", "#FBE6B8", "#2E8B45", egg)],
  [/biryani/i, grains("#E7A93C", "#FFF0CC", "#8A3B12", <path d="M50 40l8-6M42 54l-7-4M60 56l6 4" stroke="#8A3B12" strokeWidth="6" strokeLinecap="round" />)],
  [/schezwan/i, grains("#E77B34", "#FBD9A5", "#2E8B45", <path d="M50 46l8-6M46 56l-6-5" stroke="#B3261E" strokeWidth="3" strokeLinecap="round" />)],
  [/lemon rice/i, grains("#F1CF45", "#FFF6CF", "#3E8E41")],
  [/khichdi|upma/i, grains("#E8CE8A", "#FFF8E3", "#3E8E41")],
  [/rice/i, grains("#F3EBD8", "#fff", "#8A5A1E")],
  [/tikka salad/i, salad(cubes)],
  [/quinoa|sprouts/i, salad(<path d="M44 48q4-6 8 0M50 56q4-6 8 0M38 54q4-6 7 0" stroke="#F6E7B5" strokeWidth="4" fill="none" strokeLinecap="round" />)],
  [/grilled chicken/i, salad(chunks("#C5712B"))],
  [/thali/i, thali],
  [/dal makhani/i, curry("#6E3218", <path d="M34 50c8-10 24-10 32 0" stroke="#F4E3CF" strokeWidth="4" fill="none" strokeLinecap="round" />)],
  [/kadai|butter masala/i, curry("#C8481C", cubes)],
  [/chilli paneer/i, curry("#A8301A", cubes)],
  [/manchurian/i, balls("#8A3B12", "#5E2A10", "#B8673A")],
  [/prawn/i, curry("#D9762B", prawns)],
  [/crab/i, curry("#B9461D", chunks("#E4703C"))],
  [/butter chicken/i, curry("#DF7A33", chunks("#F2B380"))],
  [/chicken roll|kathi/i, roll],
  [/chettinad|rogan|kung pao|chicken|mutton/i, curry("#8E2F16", chunks("#C9793F"))],
  [/fish/i, fish],
  [/vada pav|dabeli|pav bhaji/i, bun("#C8481C")],
  [/pani puri/i, puris],
  [/bhel/i, grains("#D9A35A", "#FCEBC8", "#B3261E", leaves)],
  [/paratha|bhature/i, flatbread],
  [/gulab/i, balls("#F0C27A", "#7A3412", "#B8673A")],
  [/rasmalai/i, balls("#F7E7B0", "#FFF9E3", "#5B9A44")],
  [/custard/i, balls("#F6D873", "#E8803A", "#FBE9AE")],
  [/brownie/i, slabs("#4A2413", "#6B371E", "#D9B48C")],
  [/chikki/i, slabs("#B8722A", "#D9983F", "#FBE3B8")],
];

const CUISINES: Record<string, string> = {
  "South Indian": "dosa",
  "North Indian": "kadai",
  Chinese: "schezwan",
  Biryani: "biryani",
  "Street Food": "pav bhaji",
  Healthy: "quinoa",
  Seafood: "prawn",
  Desserts: "gulab",
};
export const cuisines = Object.keys(CUISINES);

/** A steel plate with the dish on it. Give a dish or a cuisine name; anything unknown is an empty plate. */
export function Plate({ of, size = 64 }: { of?: string; size?: number }) {
  const name = of ? (CUISINES[of] ?? of) : "";
  return (
    <svg viewBox="0 0 100 100" width={size} height={size} aria-hidden="true">
      <circle cx="50" cy="50" r="47" fill="#AEBABC" />
      <circle cx="50" cy="50" r="45" fill="#DCE3E4" />
      <circle cx="50" cy="50" r="37" fill="#EEF2F2" />
      {FOOD.find(([pattern]) => pattern.test(name))?.[1]}
    </svg>
  );
}

/** The plate's rim fills up in five parts as the order moves along. */
export function PlateWithSteps({ of, done, label }: { of: string; done: number; label: string }) {
  const r = 102;
  const point = (degrees: number) => {
    const a = ((degrees - 90) * Math.PI) / 180;
    return `${110 + r * Math.cos(a)} ${110 + r * Math.sin(a)}`;
  };
  return (
    <div className="plate-steps" role="img" aria-label={label}>
      <svg viewBox="0 0 220 220" width="220" height="220">
        {[0, 1, 2, 3, 4].map((i) => (
          <path
            key={i}
            d={`M${point(i * 72 + 5)}A${r} ${r} 0 0 1 ${point(i * 72 + 67)}`}
            fill="none"
            stroke={i < done ? "var(--theme)" : "#D3DCDB"}
            strokeWidth="9"
            strokeLinecap="round"
          />
        ))}
      </svg>
      <Plate of={of} size={176} />
    </div>
  );
}
