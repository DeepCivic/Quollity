import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const shortId = (id?: string | null) => (id ? id.replace(/^m-/, "").slice(0, 8) : "");

export function when(ms?: number | null) {
  if (!ms) return "";
  return new Date(ms).toISOString().slice(0, 16).replace("T", " ");
}

export function num(v: number | null | undefined, digits = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "";
  if (Number.isInteger(v)) return v.toLocaleString("en-GB");
  return Math.abs(v) >= 100 ? v.toFixed(0) : v.toPrecision(digits);
}

export function bytes(v: number | null | undefined) {
  if (v === null || v === undefined) return "";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let x = v;
  while (x >= 1024 && i < units.length - 1) {
    x /= 1024;
    i++;
  }
  return `${x.toFixed(i ? 1 : 0)} ${units[i]}`;
}

export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "" : `${(v * 100).toFixed(0)}%`);
