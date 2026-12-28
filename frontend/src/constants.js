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
export const REPO_ACTIONS_URL =
  "https://github.com/Nithish34/eventscout/actions/workflows/collect-events.yml";
