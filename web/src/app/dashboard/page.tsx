import { redirect } from "next/navigation";
import { HOME } from "@/lib/edition";

// Legacy route: the connected workspace lives under /modules.
export default function Page() {
  redirect(HOME as never);
}
