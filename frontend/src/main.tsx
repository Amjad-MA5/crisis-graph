import { useState } from "react";
import { createRoot } from "react-dom/client";
import "maplibre-gl/dist/maplibre-gl.css";
import "./styles.css";
import App from "./App";
import SimpleApp from "./simple/SimpleApp";

/** Simple one-screen view by default; the detailed analyst view is one click away (?view=analyst). */
function Root() {
  const [view, setView] = useState(new URLSearchParams(location.search).get("view") === "analyst" ? "analyst" : "simple");
  const go = (v: string) => {
    const u = new URL(location.href);
    if (v === "analyst") u.searchParams.set("view", "analyst"); else { u.searchParams.delete("view"); u.hash = ""; }
    history.replaceState(null, "", u.toString());
    setView(v);
  };
  return view === "analyst" ? <App onSimple={() => go("simple")} /> : <SimpleApp onDetails={() => go("analyst")} />;
}

createRoot(document.getElementById("root")!).render(<Root />);
