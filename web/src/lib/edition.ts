/**
 * Product edition, fixed at build time by NEXT_PUBLIC_EDITION.
 *
 * "doc-control" builds Krov Document Control: the same server and the same document-control
 * workspace, with a sidebar of only Document control, Audit trail and Settings (users,
 * roles, security, 21 CFR Part 11) and its own name and logo. Anything else builds the full
 * Krov WorkAgent.
 */
export const DOC_CONTROL_ONLY = process.env.NEXT_PUBLIC_EDITION === "doc-control";

export const PRODUCT_NAME = DOC_CONTROL_ONLY ? "Krov Document Control" : "Krov WorkAgent";
export const PRODUCT_LOGO = DOC_CONTROL_ONLY ? "/krov-doccontrol-logo.svg" : "/krov-workagent-logo.svg";
/** Where people land after signing in. */
export const HOME = DOC_CONTROL_ONLY ? "/modules/doc-control" : "/modules/dashboard";
