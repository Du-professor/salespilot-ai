<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { IconArrowLeft, IconRefresh, IconShieldLock } from "@tabler/icons-vue";
import type { CaptchaChallenge, LoginPortal } from "../api/salespilot";

const USERNAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$/;

const props = defineProps<{
  busy: boolean;
  portal: LoginPortal;
  lockoutSeconds?: number;
  captcha?: CaptchaChallenge | null;
  captchaLoading?: boolean;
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
  password.value = "";
  captchaAnswer.value = "";
  validationError.value = "";
});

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
    validationError.value = "账号须以字母或数字开头，长度 2–64 位，仅支持字母、数字、点、下划线和短横线。";
    return;
  }
  if (!password.value) {
    validationError.value = "请输入登录密码。";
    return;
  }
  if (password.value.length < 8) {
    validationError.value = "登录密码长度不能少于 8 位。";
    return;
  }
  let captchaPayload: { id: string; answer: string } | undefined;
  if (showCaptcha.value && props.captcha) {
    const cleanAnswer = captchaAnswer.value.trim();
    if (!cleanAnswer) {
      validationError.value = "请输入动态验证码。";
      return;
    }
    captchaPayload = { id: props.captcha.captcha_id, answer: cleanAnswer };
  }
  validationError.value = "";
  emit("login", cleanUsername, password.value, props.portal, captchaPayload);
  password.value = "";
  captchaAnswer.value = "";
}
</script>

<template>
  <div class="login-portal-shell">
    <div class="login-portal-meta">
      <span class="outcome" :class="isAdminPortal ? 'pass' : 'unknown'">
        {{ isAdminPortal ? "后台管理端入口" : "销售工作台入口" }}
      </span>
      <p class="intro">
        {{
          isAdminPortal
            ? "仅限管理员账号登录，用于管理知识库资料、模型 API 配置及员工账户。"
            : "请使用销售或员工账号登录工作台（管理员账号请切换至后台管理员入口）。"
        }}
      </p>
    </div>

    <form
      class="login-form"
      :aria-label="isAdminPortal ? '后台管理员登录' : '销售工作台登录'"
      novalidate
      @submit.prevent="submit"
    >
      <label class="form-field">
        <span>{{ isAdminPortal ? "管理员账号" : "员工账号" }}</span>
        <input
          v-model.trim="username"
          name="username"
          autocomplete="username"
          maxlength="64"
          pattern="[A-Za-z0-9][A-Za-z0-9._-]{1,63}"
          title="账号须以字母或数字开头，长度 2–64 位，仅支持字母、数字、点、下划线和短横线。"
          required
          :disabled="busy || isLocked"
          :placeholder="isAdminPortal ? '输入管理员账号' : '输入销售/员工账号'"
        />
      </label>
      <label class="form-field">
        <span>密码</span>
        <input
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          minlength="8"
          maxlength="256"
          required
          :disabled="busy || isLocked"
          placeholder="输入登录密码（至少 8 位）"
        />
      </label>
      <div v-if="showCaptcha && captcha" class="form-field">
        <span>动态验证码</span>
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
            placeholder="输入右侧 4 位字符"
          />
          <button
            class="captcha-image-button"
            type="button"
            title="点击刷新动态验证码"
            aria-label="点击刷新动态验证码"
            :disabled="busy || captchaLoading"
            @click="emit('refreshCaptcha', portal)"
          >
            <img :src="captcha.image_data_uri" alt="动态验证码" class="captcha-image" />
          </button>
          <button
            class="text-button captcha-refresh-button"
            type="button"
            :disabled="busy || captchaLoading"
            @click="emit('refreshCaptcha', portal)"
          >
            <IconRefresh :size="14" aria-hidden="true" />
            {{ captchaLoading ? "刷新中…" : "换一张" }}
          </button>
        </div>
      </div>
      <p v-if="validationError" class="login-inline-error" role="alert">{{ validationError }}</p>
      <p v-else-if="isLocked" class="login-lockout-note" role="status">
        当前入口已临时锁定，请等待 {{ remainingLockout }} 秒后重试。
      </p>
      <button class="primary-button" type="submit" :disabled="busy || isLocked">
        {{
          busy
            ? "登录中…"
            : isLocked
              ? `已锁定（${remainingLockout}s 后可重试）`
              : isAdminPortal
                ? "登录管理后台"
                : "登录销售工作台"
        }}
      </button>
    </form>

    <div class="login-switch-bar">
      <span class="muted">{{ isAdminPortal ? "需要使用销售端发起选型？" : "系统管理员？" }}</span>
      <button
        class="text-button portal-switch-button"
        type="button"
        :disabled="busy"
        @click="emit('switchPortal', isAdminPortal ? 'sales' : 'admin')"
      >
        <IconArrowLeft v-if="isAdminPortal" :size="15" aria-hidden="true" />
        <IconShieldLock v-else :size="15" aria-hidden="true" />
        {{ isAdminPortal ? "返回销售登录" : "后台管理员登录" }}
      </button>
    </div>
  </div>
</template>
