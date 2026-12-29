import {
  getTomTomTileUrl,
  getTomTomTrafficFlowUrl,
  hasTomTomKey,
} from "./services/tomtom";

export const CATEGORY_LABELS = {
  all: "All",
  hackathon: "Hackathons",
  paper_presentation: "Paper Presentations",
  conference: "Conferences",
  workshop: "Workshops",
  meetup: "Meetups",
  ctf: "CTF & Security",
  case_challenge: "Case Challenges",
  fellowship: "Fellowships",
  ideathon: "Ideathons",
  competition: "Competitions",
};

export const CATEGORY_SINGULAR_LABELS = {
  all: "All",
  hackathon: "Hackathon",
  paper_presentation: "Paper Presentation",
  conference: "Conference",
  workshop: "Workshop",
  meetup: "Meetup",
  ctf: "CTF & Security",
  case_challenge: "Case Challenge",
  fellowship: "Fellowship",
  ideathon: "Ideathon",
  competition: "Competition",
};

export const CATEGORY_KEYS = [
  "all",
  "hackathon",
  "paper_presentation",
  "conference",
  "workshop",
  "meetup",
  "ctf",
  "case_challenge",
  "fellowship",
  "ideathon",
  "competition",
];

export const CATEGORY_COLORS = {
  hackathon: "#0d5c54",
  paper_presentation: "#b34919",
  conference: "#1d4973",
  workshop: "#8c7410",
  meetup: "#1e5470",
  ctf: "#8c2323",
  case_challenge: "#513582",
  fellowship: "#245c3f",
  ideathon: "#752a48",
  competition: "#4a5261",
};

export const SOURCE_LABELS = {
  unstop: "Unstop",
  devfolio: "Devfolio",
  devpost: "Devpost",
  mlh: "MLH",
  hackerearth: "HackerEarth",
  luma: "Luma",
  dev_events: "Dev.events",
  gdg: "GDG",
  cncf: "CNCF",
  codeforces: "Codeforces",
  wikicfp: "WikiCFP",
  confs_tech: "Confs.tech",
  knowafest: "KnowAFest",
  easychair: "EasyChair CFP",
  ccfddl: "CCF-Deadlines",
  ctftime: "CTFtime",
  fossunited: "FOSS United",
  hackclub: "Hack Club",
  codechef: "CodeChef",
  leetcode: "LeetCode",
  atcoder: "AtCoder",
  meetup: "Meetup",
};

export const MODE_LABELS = {
  offline: "In-Person",
  hybrid: "Hybrid",
  online: "Online",
};

export const QUICK_SUGGESTIONS = [
  { label: "AI", query: "AI" },
  { label: "Bengaluru", query: "Bengaluru" },
  { label: "Online", query: "online" },
  { label: "Free", query: "free" },
  { label: "Hackathon", query: "hackathon" },
  { label: "Research", query: "research" },
  { label: "Cloud", query: "cloud" },
  { label: "CTF", query: "ctf" },
  { label: "Meetup", query: "meetup" },
  { label: "Fellowship", query: "fellowship" },
  { label: "Codeforces", query: "codeforces" },
];

export const DEFAULT_LOCATION = {
  label: "Bengaluru, India",
  lat: 12.9716,
  lng: 77.5946,
  kind: "default", // default | gps | manual | ip
};

export const STORAGE_LOC_KEY = "eventscout_location_v1";
export const STORAGE_SAVED_KEY = "eventscout_saved_v1";
export const STORAGE_RECENT_SEARCHES_KEY = "eventscout_recent_searches_v1";
export const REPO_ACTIONS_URL =
  "https://github.com/Nithish34/eventscout/actions/workflows/collect-events.yml";

export const RADIUS_OPTIONS = [
  { value: "", label: "Any Distance" },
  { value: "10", label: "Within 10 km" },
  { value: "25", label: "Within 25 km" },
  { value: "50", label: "Within 50 km" },
  { value: "100", label: "Within 100 km" },
  { value: "250", label: "Within 250 km" },
  { value: "600", label: "Within 600 km" },
  { value: "1500", label: "Within 1,500 km" },
];

export const DATE_WINDOW_OPTIONS = [
  { value: "all", label: "Any Date" },
  { value: "today", label: "Today" },
  { value: "week", label: "This Week (≤ 7d)" },
  { value: "month", label: "This Month (≤ 30d)" },
  { value: "quarter", label: "Next 90 Days" },
  { value: "custom", label: "Custom Range…" },
];

export const FILTER_PRESETS = [
  {
    id: "free-local",
    label: "Free In-Person",
    patch: { mode: "offline", fee: "free", category: "all" },
  },
  {
    id: "online-hacks",
    label: "Online Hackathons",
    patch: { category: "hackathon", mode: "online" },
  },
  {
    id: "with-prizes",
    label: "With Prizes",
    patch: { hasPrize: true },
  },
  {
    id: "this-week",
    label: "This Week",
    patch: { dateWindow: "week" },
  },
  {
    id: "india-ctfs",
    label: "CTFs",
    patch: { category: "ctf", mode: "all" },
  },
  {
    id: "paper-cfps",
    label: "Paper CFPs",
    patch: { category: "paper_presentation", mode: "all" },
  },
];

export const FALLBACK_BASEMAPS = {
  light: {
    label: "Light",
    base: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
    overlay:
      "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
    maxZoom: 16,
    attribution: "© Esri",
  },
  street: {
    label: "Street",
    base: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    overlay: null,
    maxZoom: 19,
    attribution: "© OpenStreetMap",
  },
  dark: {
    label: "Dark",
    base: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
    overlay: null,
    maxZoom: 19,
    attribution: "© CARTO",
  },
};

export const TRAFFIC_OVERLAY_URL = hasTomTomKey() ? getTomTomTrafficFlowUrl() : null;

export const BASEMAPS = hasTomTomKey()
  ? {
      light: {
        label: "Light",
        base: getTomTomTileUrl("main"),
        overlay: null,
        maxZoom: 18,
        attribution: "© TomTom",
        isTomTom: true,
      },
      street: {
        label: "Traffic",
        base: getTomTomTileUrl("main"),
        overlay: getTomTomTrafficFlowUrl(),
        maxZoom: 18,
        attribution: "© TomTom",
        isTomTom: true,
        hasTraffic: true,
      },
      dark: {
        label: "Dark",
        base: getTomTomTileUrl("night"),
        overlay: null,
        maxZoom: 18,
        attribution: "© TomTom",
        isTomTom: true,
      },
    }
  : FALLBACK_BASEMAPS;
