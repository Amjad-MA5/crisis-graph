import { useState } from "react";
import { createRoot } from "react-dom/client";
import "maplibre-gl/dist/maplibre-gl.css";
import "./styles.css";
import App from "./App";
import SimpleApp from "./simple/SimpleApp";

/** The one-screen view. The detailed view has no button; it opens with ?view=analyst in the address. */
function Root() {
  const [view, setView] = useState(new URLSearchParams(location.search).get("view") === "analyst" ? "analyst" : "simple");
  // going back keeps the same scenario and the same moment
  const back = (s: string, t: string) => {
    const u = new URL(location.href);
    u.searchParams.set("s", s);
    u.searchParams.set("t", t);
    u.searchParams.delete("view");
    u.hash = "";
    history.replaceState(null, "", u.toString());
    setView("simple");
  };
  return view === "analyst" ? <App onSimple={back} /> : <SimpleApp />;
}

createRoot(document.getElementById("root")!).render(<Root />);
