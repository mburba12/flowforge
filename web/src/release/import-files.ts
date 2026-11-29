"use client";

import { useEffect, useRef } from "react";

import { fileBlob, get } from "./client";

/**
 * Files uploaded to a section's Files drawer are only stored. For sections that have an
 * importer, the drawer offers "Import", which hands the stored file to that importer (the
 * same preview and checks as choosing the file on the importer itself).
 */
const IMPORTERS: Record<string, { test: RegExp; what: string }> = {
  banking: { test: /\.(csv|ofx|qfx|txt)$/i, what: "Import as a bank statement" },
  payroll: { test: /\.(csv|txt)$/i, what: "Import employees from this payroll export" },
  shipping: { test: /\.(csv|txt)$/i, what: "Import tracking numbers" },
  inventory: { test: /\.(csv|txt)$/i, what: "Import stock counts" },
};

export function importAction(section: string, filename: string): string | null {
  const importer = IMPORTERS[section];
  return importer && importer.test.test(filename) ? importer.what : null;
}

type Request = { section: string; id: string; filename: string };
const EVENT = "ff:import-file";

/** Send a stored file to its section's importer (navigating there if needed). */
export function requestImport(request: Request): void {
  const path = `/modules/${request.section}`;
  if (window.location.pathname === path) {
    window.dispatchEvent(new CustomEvent<Request>(EVENT, { detail: request }));
  } else {
    window.location.assign(`${path}?import=${encodeURIComponent(request.id)}`);
  }
}

async function toFile(request: { id: string; filename: string }): Promise<File> {
  const blob = await fileBlob(`/api/v1/files/${request.id}/content`);
  return new File([blob], request.filename, { type: blob.type || "text/csv" });
}

/**
 * In an importer's workspace: receive files sent from the Files drawer, either on this page
 * (an event) or after navigating here (`?import=<file id>` in the address).
 */
export function useImportedFile(section: string, onFile: (file: File) => void, onError: (message: string) => void): void {
  const handler = useRef(onFile);
  const failed = useRef(onError);
  useEffect(() => {
    handler.current = onFile;
    failed.current = onError;
  });
  useEffect(() => {
    const deliver = (request: { id: string; filename: string }) =>
      toFile(request)
        .then((f) => handler.current(f))
        .catch((e: unknown) => failed.current(e instanceof Error ? e.message : "The file could not be read"));
    const params = new URLSearchParams(window.location.search);
    const id = params.get("import");
    if (id) {
      params.delete("import");
      const rest = params.toString();
      window.history.replaceState(null, "", `${window.location.pathname}${rest ? `?${rest}` : ""}`);
      get<{ id: string; filename: string }[]>("/api/v1/files", { section })
        .then((files) => {
          const hit = files.find((f) => f.id === id);
          if (hit) void deliver(hit);
          else failed.current("That file is no longer in this section.");
        })
        .catch((e: unknown) => failed.current(e instanceof Error ? e.message : "The file could not be read"));
    }
    const listen = (event: Event) => {
      const detail = (event as CustomEvent<Request>).detail;
      if (detail?.section === section) void deliver(detail);
    };
    window.addEventListener(EVENT, listen);
    return () => window.removeEventListener(EVENT, listen);
  }, [section]);
}
