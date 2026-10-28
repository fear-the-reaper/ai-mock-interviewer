// Browser-only app: the interview room needs AudioContext / WebRTC and the Supabase
// session lives in the browser (DECISIONS.md: frontend is CSR-only).
export const ssr = false;
