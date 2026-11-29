import { redirect } from "next/navigation";
import { HOME } from "@/lib/edition";

export default function Page() {
  redirect(HOME as never);
}
