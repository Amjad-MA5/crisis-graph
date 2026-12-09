const P = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };

export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  const s = { width: size, height: size, viewBox: "0 0 24 24", "aria-hidden": true };
  switch (name) {
    case "people": return <svg {...s}><g {...P}><circle cx="9" cy="8" r="3.2" /><path d="M3 19c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5" /><circle cx="17" cy="9" r="2.4" /><path d="M16 13.6c2.8.2 5 2 5 4.9" /></g></svg>;
    case "flame": return <svg {...s}><g {...P}><path d="M12 21c-4 0-6.5-2.6-6.5-6 0-4 3.5-5.5 3.5-10 2.5 1.5 4 3.6 4.5 6 1-1 1.5-2.2 1.6-3.6 2 1.8 3.4 4.4 3.4 7.4 0 3.6-2.5 6.2-6.5 6.2z" /></g></svg>;
    case "bolt": return <svg {...s}><g {...P}><path d="M13 2 4 14h7l-1 8 9-12h-7z" /></g></svg>;
    case "gauge": return <svg {...s}><g {...P}><path d="M4 18a8 8 0 1 1 16 0" /><path d="m12 18 4-6" /></g></svg>;
    case "shield": return <svg {...s}><g {...P}><path d="M12 3 4.5 6v6c0 4.4 3.2 7.7 7.5 9 4.3-1.3 7.5-4.6 7.5-9V6z" /></g></svg>;
    case "grid": return <svg {...s}><g {...P}><circle cx="5" cy="6" r="2" /><circle cx="19" cy="6" r="2" /><circle cx="12" cy="18" r="2" /><path d="M7 6h10M6 8l5 8.3M18 8l-5 8.3" /></g></svg>;
    case "clock": return <svg {...s}><g {...P}><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3 2" /></g></svg>;
    case "warn": return <svg {...s}><g {...P}><path d="M12 3 2.5 20h19z" /><path d="M12 10v4.5M12 17.5v.1" /></g></svg>;
    case "hourglass": return <svg {...s}><g {...P}><path d="M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9s8 4 8 9" /></g></svg>;
    case "check": return <svg {...s}><g {...P}><circle cx="12" cy="12" r="9" /><path d="m8 12.5 2.7 2.7L16.5 9.5" /></g></svg>;
    case "spark": return <svg {...s}><g {...P}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" /></g></svg>;
    default: return <svg {...s}><circle cx="12" cy="12" r="4" fill="currentColor" /></svg>;
  }
}

export function Logo() {
  return (
    <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden>
      <circle cx="13" cy="13" r="11" fill="none" stroke="#36e2ff" strokeOpacity=".5" strokeWidth="1.5" />
      <circle cx="13" cy="13" r="6.5" fill="none" stroke="#8b7bff" strokeWidth="1.5" />
      <circle cx="13" cy="13" r="2.6" fill="#36e2ff" />
      <circle cx="21.5" cy="8" r="1.6" fill="#36e2ff" /><circle cx="5" cy="17.5" r="1.4" fill="#8b7bff" />
    </svg>
  );
}
