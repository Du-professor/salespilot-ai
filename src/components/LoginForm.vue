<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { IconArrowLeft, IconRefresh, IconShieldLock } from "@tabler/icons-vue";
import type { CaptchaChallenge, LoginPortal } from "../api/salespilot";
import { t } from "../i18n";

const USERNAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$/;

const props = defineProps<{
  busy: boolean;
  portal: LoginPortal;
  lockoutSeconds?: number;
  captcha?: CaptchaChallenge | null;
  captchaLoading?: boolean;
  clearPasswordTrigger?: number;
}>();
const emit = defineEmits<{
  login: [username: string, password: string, portal: LoginPortal, captcha?: { id: string; answer: string }];
  switchPortal: [portal: LoginPortal];
  refreshCaptcha: [portal: LoginPortal];
}>();

const username = ref("");
const password = ref("");
const captchaAnswer = ref("");
const validationError = ref("");

const isAdminPortal = computed(() => props.portal === "admin");
const remainingLockout = computed(() => Math.max(0, props.lockoutSeconds ?? 0));
const isLocked = computed(() => remainingLockout.value > 0);
const showCaptcha = computed(() => Boolean(props.captcha) && !isLocked.value);

watch(() => props.portal, () => {
  captchaAnswer.value = "";
  validationError.value = "";
});

watch(() => props.clearPasswordTrigger, () => {
  password.value = "";
  captchaAnswer.value = "";
});

function handleSwitchPortal(nextPortal: LoginPortal) {
  password.value = "";
  captchaAnswer.value = "";
  validationError.value = "";
  emit("switchPortal", nextPortal);
}

watch(() => props.captcha?.captcha_id, () => {
  captchaAnswer.value = "";
});

watch([username, captchaAnswer], () => {
  if (validationError.value) validationError.value = "";
});

function submit() {
  if (props.busy || isLocked.value) return;
  const cleanUsername = username.value.trim();
  if (!USERNAME_PATTERN.test(cleanUsername)) {
    validationError.value = t("auth.usernameRule");
    return;
  }
  if (!password.value) {
    validationError.value = t("auth.passwordRequired");
    return;
  }
  if (password.value.length < 8) {
    validationError.value = t("auth.passwordTooShort");
    return;
  }
  let captchaPayload: { id: string; answer: string } | undefined;
  if (showCaptcha.value && props.captcha) {
    const cleanAnswer = captchaAnswer.value.trim();
    if (!cleanAnswer) {
      validationError.value = t("auth.captchaRequired");
      return;
    }
    captchaPayload = { id: props.captcha.captcha_id, answer: cleanAnswer };
  }
  validationError.value = "";
  emit("login", cleanUsername, password.value, props.portal, captchaPayload);
  captchaAnswer.value = "";
}
</script>

<template>
  <div class="login-portal-shell">
    <div class="login-portal-meta">
      <span class="outcome" :class="isAdminPortal ? 'pass' : 'unknown'">
        {{ isAdminPortal ? t("auth.adminEntryTag") : t("auth.salesEntryTag") }}
      </span>
      <p class="intro">
        {{ isAdminPortal ? t("auth.adminEntryHint") : t("auth.salesEntryHint") }}
      </p>
    </div>

    <form
      class="login-form"
      :aria-label="isAdminPortal ? t('auth.adminPortalTitle') : t('auth.salesPortalTitle')"
      novalidate
      @submit.prevent="submit"
    >
      <label class="form-field">
        <span>{{ isAdminPortal ? t("auth.adminAccountLabel") : t("auth.salesAccountLabel") }}</span>
        <input
          v-model.trim="username"
          name="username"
          autocomplete="username"
          maxlength="64"
          pattern="[A-Za-z0-9][A-Za-z0-9._\-]{1,63}"
          :title="t('auth.usernameRule')"
          required
          :disabled="busy || isLocked"
          :placeholder="isAdminPortal ? t('auth.adminAccountPlaceholder') : t('auth.salesAccountPlaceholder')"
        />
      </label>
      <label class="form-field">
        <span>{{ t("auth.passwordLabel") }}</span>
        <input
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          minlength="8"
          maxlength="256"
          required
          :disabled="busy || isLocked"
          :placeholder="t('auth.passwordPlaceholder')"
        />
      </label>
      <div v-if="showCaptcha && captcha" class="form-field">
        <span>{{ t("auth.captchaLabel") }}</span>
        <div class="captcha-field-row">
          <input
            v-model.trim="captchaAnswer"
            name="captcha"
            type="text"
            autocomplete="off"
            spellcheck="false"
            maxlength="8"
            required
            :disabled="busy || isLocked"
            :placeholder="t('auth.captchaPlaceholder')"
          />
          <button
            class="captcha-image-button"
            type="button"
            :title="t('auth.captchaTitle')"
            :aria-label="t('auth.captchaTitle')"
            :disabled="busy || captchaLoading"
            @click="emit('refreshCaptcha', portal)"
          >
            <img :src="captcha.image_data_uri" :alt="t('auth.captchaLabel')" class="captcha-image" />
          </button>
          <button
            class="text-button captcha-refresh-button"
            type="button"
            :disabled="busy || captchaLoading"
            @click="emit('refreshCaptcha', portal)"
          >
            <IconRefresh :size="14" aria-hidden="true" />
            {{ captchaLoading ? t("auth.captchaRefreshing") : t("auth.captchaRefresh") }}
          </button>
        </div>
      </div>
      <p v-if="validationError" class="login-inline-error" role="alert">{{ validationError }}</p>
      <p v-else-if="isLocked" class="login-lockout-note" role="status">
        {{ t("auth.lockoutNote", { seconds: remainingLockout }) }}
      </p>
      <button class="primary-button" type="submit" :disabled="busy || isLocked">
        {{
          busy
            ? t("auth.loggingIn")
            : isLocked
              ? t("auth.lockedButton", { seconds: remainingLockout })
              : isAdminPortal
                ? t("auth.loginAdminBtn")
                : t("auth.loginSalesBtn")
        }}
      </button>
    </form>

    <div class="login-switch-bar">
      <span class="muted">{{ isAdminPortal ? t("auth.switchToSalesPrompt") : t("auth.switchToAdminPrompt") }}</span>
      <button
        class="text-button portal-switch-button"
        type="button"
        :disabled="busy"
        @click="handleSwitchPortal(isAdminPortal ? 'sales' : 'admin')"
      >
        <IconArrowLeft v-if="isAdminPortal" :size="15" aria-hidden="true" />
        <IconShieldLock v-else :size="15" aria-hidden="true" />
        {{ isAdminPortal ? t("auth.switchToSalesBtn") : t("auth.switchToAdminBtn") }}
      </button>
    </div>
  </div>
</template>
