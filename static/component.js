const bindDialogLightDismiss = (dialog) => {
  if (!dialog || dialog.dataset.lightDismissBound) return;
  dialog.dataset.lightDismissBound = "1";
  if ("closedBy" in HTMLDialogElement.prototype) return;

  const isOutside = (event) => {
    const rect = dialog.getBoundingClientRect();
    return (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    );
  };

  let pressedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    pressedOutside = isOutside(event);
  });
  dialog.addEventListener("pointerup", (event) => {
    if (pressedOutside && isOutside(event)) {
      dialog.close();
    }
    pressedOutside = false;
  });
};

document.addEventListener("alpine:init", () => {
  Alpine.data("confirmCards", (config = {}) => ({
    open: config.initialOpen ?? false,
    count: config.initialCount ?? 0,
    title: config.title ?? "Item",

    toggle() {
      this.open = !this.open;
    },

    increment() {
      this.count += 1;
    },

    decrement() {
      this.count -= 1;
    },
  }));

  Alpine.data("otpVerification", (config = {}) => ({
    otpCode: "",
    cooldown: Number(config.initialCooldown ?? 0),
    cooldownTotal: Number(config.cooldownTotal ?? 60),
    verifyUrl: config.verifyUrl || "/auth/verify-email/otp",
    resendUrl: config.resendUrl || "/auth/verify-email/resend",
    loading: false,
    resending: false,
    errorMessage: "",
    successMessage: "",
    _timer: null,

    init() {
      if (this.cooldown > 0) {
        this.startCooldown(this.cooldown);
      }
    },

    destroy() {
      if (this._timer) {
        clearInterval(this._timer);
      }
    },

    startCooldown(seconds) {
      if (this._timer) clearInterval(this._timer);
      this.cooldown = Math.max(0, Number(seconds) || 0);
      if (this.cooldown <= 0) return;
      this._timer = setInterval(() => {
        if (this.cooldown > 0) {
          this.cooldown -= 1;
        }
        if (this.cooldown <= 0) {
          clearInterval(this._timer);
          this._timer = null;
        }
      }, 1000);
    },

    sanitizeOtp() {
      this.otpCode = (this.otpCode || "").replace(/\D/g, "").slice(0, 6);
    },

    async submitOtp() {
      this.sanitizeOtp();
      this.errorMessage = "";
      this.successMessage = "";

      if (this.otpCode.length !== 6) {
        this.errorMessage = "Please enter the full 6-digit verification code.";
        return;
      }

      this.loading = true;
      try {
        const resp = await fetch(this.verifyUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ otp_code: this.otpCode }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.errorMessage = data.error || "Invalid or expired verification code.";
          return;
        }
        this.successMessage = data.message || "Email verified!";
        window.location.href = data.redirect_url || "/onboarding";
      } catch (_err) {
        this.errorMessage = "Network error while verifying code. Please try again.";
      } finally {
        this.loading = false;
      }
    },

    async resendCode() {
      if (this.cooldown > 0 || this.resending) return;
      this.resending = true;
      this.errorMessage = "";
      this.successMessage = "";

      try {
        const resp = await fetch(this.resendUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({}),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.errorMessage = data.error || "Could not resend verification email.";
          if (data.retry_after) {
            this.startCooldown(data.retry_after);
          }
          return;
        }
        this.successMessage = data.message || "A new verification code has been sent.";
        this.startCooldown(data.cooldown ?? this.cooldownTotal);
      } catch (_err) {
        this.errorMessage = "Network error while resending verification email.";
      } finally {
        this.resending = false;
      }
    },
  }));

  Alpine.data("onboardingWizard", (config = {}) => ({
    step: 1,
    totalSteps: 3,
    submitting: false,
    errorMessage: "",
    submitUrl: config.submitUrl || "/onboarding",
    form: {
      business_name: config.initialName || "",
      category: "retail",
      currency: "USD",
      country: "US",
      timezone: "UTC",
      starter_extensions: Array.isArray(config.defaultExtensions)
        ? [...config.defaultExtensions]
        : [],
    },

    nextStep() {
      this.errorMessage = "";
      if (this.step === 1 && (!this.form.business_name || this.form.business_name.trim().length < 2)) {
        this.errorMessage = "Please enter a business name (at least 2 characters).";
        return;
      }
      if (this.step < this.totalSteps) {
        this.step += 1;
      }
    },

    prevStep() {
      this.errorMessage = "";
      if (this.step > 1) {
        this.step -= 1;
      }
    },

    toggleStarter(extId) {
      const idx = this.form.starter_extensions.indexOf(extId);
      if (idx === -1) {
        this.form.starter_extensions.push(extId);
      } else {
        this.form.starter_extensions.splice(idx, 1);
      }
    },

    isSelected(extId) {
      return this.form.starter_extensions.includes(extId);
    },

    async submitOnboarding() {
      this.errorMessage = "";
      if (!this.form.business_name || this.form.business_name.trim().length < 2) {
        this.step = 1;
        this.errorMessage = "Business name must be at least 2 characters.";
        return;
      }

      this.submitting = true;
      try {
        const resp = await fetch(this.submitUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify(this.form),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.errorMessage = data.error || "Failed to complete onboarding.";
          return;
        }
        window.location.href = data.redirect_url || "/dashboard";
      } catch (_err) {
        this.errorMessage = "Network error while saving workspace settings.";
      } finally {
        this.submitting = false;
      }
    },
  }));

  Alpine.data("extensionManager", (config = {}) => ({
    extensions: Array.isArray(config.extensions) ? config.extensions : [],
    logs: Array.isArray(config.logs) ? config.logs : [],
    drawerOpen: false,
    activeExtension: null,
    draftConfig: {},
    fieldErrors: {},
    statusBanner: "",
    errorBanner: "",
    saving: false,
    togglingId: null,
    dispatching: false,
    testEvent: {
      event_name: "order.created",
      order_id: "1045",
      sku: "SKU-209",
      amount: 145,
      remaining_stock: 6,
    },

    init() {
      this.$nextTick(() => {
        if (this.$refs.configDrawer) {
          bindDialogLightDismiss(this.$refs.configDrawer);
        }
      });
    },

    openConfigDrawer(ext) {
      this.activeExtension = ext;
      this.draftConfig = { ...(ext.config || {}) };
      this.fieldErrors = {};
      this.errorBanner = "";
      this.drawerOpen = true;
      if (this.$refs.configDrawer && !this.$refs.configDrawer.open) {
        this.$refs.configDrawer.showModal();
      }
    },

    onDrawerClosed() {
      this.drawerOpen = false;
      this.activeExtension = null;
      this.fieldErrors = {};
    },

    closeDrawer() {
      if (this.$refs.configDrawer && this.$refs.configDrawer.open) {
        this.$refs.configDrawer.close();
      } else {
        this.onDrawerClosed();
      }
    },

    schemaEntries() {
      if (!this.activeExtension || !this.activeExtension.config_schema) return [];
      const props = this.activeExtension.config_schema.properties || {};
      return Object.entries(props).map(([key, spec]) => ({ key, ...spec }));
    },

    async toggleExtension(ext) {
      this.togglingId = ext.id;
      this.statusBanner = "";
      this.errorBanner = "";
      try {
        const resp = await fetch(`/api/extensions/${ext.id}/toggle`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ enabled: !ext.enabled }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.errorBanner = data.error || "Failed to toggle extension.";
          return;
        }
        ext.enabled = data.extension.enabled;
        ext.config = data.extension.config || ext.config;
        this.statusBanner = data.message || `${ext.name} updated.`;
      } catch (_err) {
        this.errorBanner = "Network error while updating extension state.";
      } finally {
        this.togglingId = null;
      }
    },

    async saveConfig() {
      if (!this.activeExtension) return;
      this.saving = true;
      this.fieldErrors = {};
      this.statusBanner = "";
      this.errorBanner = "";

      try {
        const resp = await fetch(`/api/extensions/${this.activeExtension.id}/config`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ config: this.draftConfig }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.fieldErrors = data.errors || {};
          this.errorBanner = data.error || "Please fix the validation errors.";
          return;
        }

        const idx = this.extensions.findIndex((e) => e.id === this.activeExtension.id);
        if (idx !== -1) {
          this.extensions[idx].config = { ...data.extension.config };
        }
        this.activeExtension.config = { ...data.extension.config };
        this.statusBanner = data.message || "Configuration saved.";
        this.closeDrawer();
      } catch (_err) {
        this.errorBanner = "Network error while saving extension settings.";
      } finally {
        this.saving = false;
      }
    },

    async dispatchTestEvent() {
      this.dispatching = true;
      this.statusBanner = "";
      this.errorBanner = "";
      try {
        const resp = await fetch("/api/events/dispatch", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({
            event_name: this.testEvent.event_name,
            payload: {
              order_id: this.testEvent.order_id,
              sku: this.testEvent.sku,
              amount: Number(this.testEvent.amount),
              remaining_stock: Number(this.testEvent.remaining_stock),
            },
          }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.errorBanner = data.error || "Failed to dispatch event.";
          return;
        }
        this.logs = data.recent_logs || this.logs;
        const matched = (data.report && data.report.matched_rules) || [];
        this.statusBanner = `Dispatched '${this.testEvent.event_name}' (${data.report.runs.length} extension run(s), ${matched.length} rule match(es)).`;
      } catch (_err) {
        this.errorBanner = "Network error while dispatching event.";
      } finally {
        this.dispatching = false;
      }
    },
  }));

  Alpine.data("dashboardShell", (config = {}) => ({
    orderModalOpen: false,
    dispatching: false,
    dispatchMessage: "",
    dispatchError: "",
    lastReport: null,
    recentLogs: Array.isArray(config.recentLogs) ? config.recentLogs : [],
    sampleOrder: config.sampleOrder || {
      order_id: "1042",
      sku: "SKU-209",
      amount: 145,
      remaining_stock: 8,
    },

    init() {
      this.$nextTick(() => {
        if (this.$refs.orderDialog) {
          bindDialogLightDismiss(this.$refs.orderDialog);
        }
      });
    },

    openOrderModal() {
      this.orderModalOpen = true;
      if (this.$refs.orderDialog && !this.$refs.orderDialog.open) {
        this.$refs.orderDialog.showModal();
      }
    },

    closeOrderModal() {
      this.orderModalOpen = false;
      if (this.$refs.orderDialog && this.$refs.orderDialog.open) {
        this.$refs.orderDialog.close();
      }
    },

    async simulateOrderEvent() {
      this.dispatching = true;
      this.dispatchMessage = "";
      this.dispatchError = "";
      try {
        const resp = await fetch("/api/events/dispatch", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({
            event_name: "order.created",
            payload: {
              order_id: this.sampleOrder.order_id,
              sku: this.sampleOrder.sku,
              amount: Number(this.sampleOrder.amount),
              remaining_stock: Number(this.sampleOrder.remaining_stock),
            },
          }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          this.dispatchError = data.error || "Failed to dispatch order.created event.";
          return;
        }
        this.lastReport = data.report;
        this.recentLogs = data.recent_logs || this.recentLogs;
        this.dispatchMessage = `Dispatched order.created -> ${data.report.runs.length} extension(s) executed, ${data.report.matched_rules.length} rule(s) matched.`;
      } catch (_err) {
        this.dispatchError = "Network error dispatching event.";
      } finally {
        this.dispatching = false;
      }
    },
  }));
});
