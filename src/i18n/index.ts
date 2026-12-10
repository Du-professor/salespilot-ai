import { computed, ref } from "vue";
import { zhCN, type I18nSchema } from "./locales/zh-CN";
import { enUS } from "./locales/en-US";

export type AppLocale = "zh-CN" | "en-US";

const STORAGE_KEY = "salespilot.locale";
const dictionaries: Record<AppLocale, Record<string, unknown>> = {
  "zh-CN": zhCN as unknown as Record<string, unknown>,
  "en-US": enUS as unknown as Record<string, unknown>,
};

function detectInitialLocale(): AppLocale {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "zh-CN" || saved === "en-US") return saved;
  } catch {
    // 忽略隐私模式或受限存储读取异常
  }
  return "zh-CN";
}

export const locale = ref<AppLocale>(detectInitialLocale());
export const isEnglish = computed(() => locale.value === "en-US");

function applyDomLocale(next: AppLocale) {
  if (typeof document !== "undefined") {
    document.documentElement.lang = next;
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // 忽略本地存储写入受限
  }
}

applyDomLocale(locale.value);

export function setLocale(next: AppLocale) {
  if (locale.value !== next) {
    locale.value = next;
  }
  applyDomLocale(next);
}

type NestedKey<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? `${Prefix}${K}`
    : NestedKey<T[K], `${Prefix}${K}.`>;
}[keyof T & string];

export type MessageKey = NestedKey<I18nSchema>;

function resolveKey(dict: Record<string, unknown>, path: string): string | null {
  let cursor: unknown = dict;
  for (const seg of path.split(".")) {
    if (!cursor || typeof cursor !== "object") return null;
    cursor = (cursor as Record<string, unknown>)[seg];
  }
  return typeof cursor === "string" ? cursor : null;
}

export function t(key: MessageKey, params?: Record<string, string | number>): string {
  const raw = resolveKey(dictionaries[locale.value], key)
    ?? resolveKey(dictionaries["zh-CN"], key)
    ?? key;
  if (!params) return raw;
  return raw.replace(/\{(\w+)\}/g, (_, token: string) =>
    token in params ? String(params[token]) : `{${token}}`,
  );
}

/** 面向存量大组件的双语文案直写辅助函数，跟随当前语言实时响应。 */
export function bi(zhText: string, enText: string): string {
  return locale.value === "en-US" ? enText : zhText;
}

export function formatDateTime(
  value: string | number | Date,
  options: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" },
): string {
  return new Intl.DateTimeFormat(locale.value, options).format(new Date(value));
}
