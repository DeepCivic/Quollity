import { useCallback, useEffect, useState } from "react";

import { api, type Team } from "@/lib/api";

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
}

/** Fetch on mount and whenever `deps` change. No cache: the record is the state (decision 15). */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): Loaded<T> {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    fn().then(
      (data) => live && setState({ data, error: null, loading: false }),
      (e: Error) => live && setState({ data: null, error: e.message, loading: false }),
    );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, reload: useCallback(() => setTick((t) => t + 1), []) };
}

/**
 * The reviewer's name. On the team server it is the signed-in person and cannot be changed: the surface
 * records that name whatever is sent (backlog R9). Elsewhere it is typed, and remembered in this browser
 * so each verdict does not ask again. The third value is true when the name comes from the sign-in.
 */
// One sign-in lookup per page load, however many rows ask: every annotation row uses this hook.
let teamOnce: Promise<Team> | null = null;

export function useReviewer(): [string, (v: string) => void, boolean] {
  const [name, setName] = useState(() => {
    try {
      return localStorage.getItem("quollity.reviewer") ?? "";
    } catch {
      return "";
    }
  });
  const [signedIn, setSignedIn] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (teamOnce ??= api.team()).then(
      (t) => live && t.team && setSignedIn(t.user),
      () => undefined, // not knowing who is signed in leaves the typed name; the surface still records the sign-in
    );
    return () => {
      live = false;
    };
  }, []);
  if (signedIn !== null) return [signedIn, () => undefined, true];
  return [
    name,
    (v) => {
      setName(v);
      try {
        localStorage.setItem("quollity.reviewer", v);
      } catch {
        /* private mode: the name lasts for the page */
      }
    },
    false,
  ];
}
