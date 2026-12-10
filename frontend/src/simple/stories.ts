/** Guided demo scripts. Each step jumps the clock to a real moment in the exercise data and explains,
 *  in one or two sentences, what Crisis Graph shows at that moment. */
export type Step = {
  t: string;             // HH:MM, Europe/Brussels
  title: string;
  text: string;
  focus?: string;        // fact key (tile / attention item) to highlight; "assets" for the grid tile
  fly?: string;          // map subject to fly to, e.g. "site:S0138"
  why?: string;          // open the "why" panel for this fact key
  ask?: string;          // type and ask this question
  handover?: boolean;    // open the handover brief
};

const CUSTOMERS = "topic:customers|customers_affected|total";

export const STORIES: Record<string, { title: string; steps: Step[] }> = {
  "SYN-2027-S2": {
    title: "Transformer fire, large outage",
    steps: [
      { t: "07:40", title: "07:38 — an alarm at Pepingen",
        text: "A transformer catches fire in a large substation. Over the next five hours 542 messages arrive on 12 channels: Teams, WhatsApp, calls, e-mail, PDFs, social media. They come in Dutch, French and English." },
      { t: "07:50", title: "One picture builds itself", focus: "site:S0138|fire_status|-", fly: "site:S0138",
        text: "Crisis Graph reads every message and turns it into simple facts with their source. The bottom line at the top right says it in one sentence." },
      { t: "08:05", title: "An estimate is shown as an estimate", focus: CUSTOMERS,
        text: "The first figure — 650,000 customers — was calculated from megawatts, not counted. Crisis Graph labels it 'Estimate' so nobody treats it as fact." },
      { t: "08:40", title: "Nobody told the firefighters", focus: "gap|untold|The fire brigade",
        text: "Elia switches a substation back on, 600 metres from the fire. A colleague notes: tell the fire brigade. Crisis Graph sees no sign that anyone did. In the exercise, they only hear 39 minutes later." },
      { t: "09:25", title: "Restoration, live on the map", focus: "assets",
        text: "As field teams report substations back, they turn green. The fire is 'under control': for fires, the fire brigade's word counts most." },
      { t: "10:05", title: "The real number arrives", focus: CUSTOMERS,
        text: "The local grid operators have now counted: 525,000 customers. The picture updates, and the old number stays in the history." },
      { t: "10:20", title: "A gap, spotted before it becomes a mistake", focus: CUSTOMERS,
        text: "The National Crisis Centre last heard 650,000, at 08:13. Crisis Graph says so and suggests a check. Watch what happens ten minutes later." },
      { t: "10:31", title: "Someone is working with old information", focus: CUSTOMERS, why: CUSTOMERS,
        text: "The National Crisis Centre publishes 650,000 customers and 'two fires'. Crisis Graph flags it within a minute, says why it matters and what to check." },
      { t: "10:53", title: "Corrected, and you can see it", focus: CUSTOMERS,
        text: "The National Crisis Centre sends a correction at 10:52. The warning clears by itself. Every fact still leads back to the original message." },
      { t: "10:53", title: "Ask in your own language", ask: "Hoeveel klanten zijn getroffen?",
        text: "Anyone can ask a question in English, Dutch or French. The answer comes only from the evidence, with its sources." },
      { t: "10:53", title: "Hand over in one click", handover: true,
        text: "The next shift gets a short briefing with sources: the bottom line, what needs attention, what changed and who may be out of date. In three languages." },
      { t: "10:53", title: "People decide",
        text: "Crisis Graph never sends messages or takes decisions. It makes sure everyone works from the same picture, and shows where they don't." },
    ],
  },
  "SYN-2027-S1": {
    title: "Winter storm with icing",
    steps: [
      { t: "13:50", title: "Storm Aurel",
        text: "Wind on the coast, ice in the Ardennes, an evening peak ahead. 560 messages over seven hours, from 12 kinds of source." },
      { t: "15:01", title: "A big number spreads fast", focus: "topic:offshore-wind|offshore_loss|-",
        text: "The control room reports 2.8 GW of offshore wind lost. Within minutes it is in press drafts and partner updates." },
      { t: "15:06", title: "Corrected — and remembered", focus: "topic:offshore-wind|offshore_loss|-", why: "topic:offshore-wind|offshore_loss|-",
        text: "2.8 GW was the installed capacity; the real loss is 1.9 GW. Crisis Graph switches to 1.9 and keeps 2.8 visible as the corrected figure." },
      { t: "18:20", title: "Not everyone got the memo", focus: "topic:load-shedding|load_shedding|-",
        text: "Three hours later the Ministry of Economy still writes 2.8 GW. The National Crisis Centre says planned power cuts have STARTED, but they are only prepared. Both are flagged." },
      { t: "18:34", title: "Fixes close the loop", focus: "topic:load-shedding|load_shedding|-",
        text: "The crisis centre corrects at 18:32 and its warning clears. The ministry never corrected, so that warning stays." },
      { t: "18:34", title: "Ask", ask: "Is load shedding activated?",
        text: "A plain question gets a sourced answer — including who said otherwise and when." },
      { t: "18:34", title: "Information only — people decide",
        text: "No message is sent and nothing is decided automatically. Crisis Graph keeps one consistent, sourced picture." },
    ],
  },
  "SYN-2027-S3": {
    title: "Cyber incident and sabotage",
    steps: [
      { t: "09:00", title: "A warning from the cyber centre",
        text: "A campaign targets European energy companies. Then intrusions, drones and shots at substations. 500 messages over seven hours." },
      { t: "11:25", title: "Office IT goes down",
        text: "At 11:20 Teams and SharePoint are shut down. The crisis moves to Jabber, WhatsApp and phone. Crisis Graph reads those too, so the picture does not break." },
      { t: "12:40", title: "Solar power drops", focus: "topic:residential-pv|pv_loss|-",
        text: "1.1 GW of home solar panels disconnect at once, confirmed by the control room." },
      { t: "13:35", title: "A worst case becomes 'news'", focus: "topic:residential-pv|pv_loss|-", why: "topic:residential-pv|pv_loss|-",
        text: "The national crisis centre reports 2.5 GW lost to a 'cyberattack'. But 2.5 GW was this morning's worst case, and the cyber centre has not confirmed an attack. Both are flagged." },
      { t: "13:59", title: "Ask", ask: "Is the cyberattack confirmed?",
        text: "The answer follows the authority for that question — the cyber centre — and shows who said otherwise." },
      { t: "13:59", title: "Information only — people decide",
        text: "Crisis Graph never sends or decides. It keeps one sourced picture, even when the normal tools are down." },
    ],
  },
};
