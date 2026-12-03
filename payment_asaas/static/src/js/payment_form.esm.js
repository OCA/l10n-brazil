/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */

/* global window, navigator */

import {RPCError, rpc} from "@web/core/network/rpc";
import {luhnValid, readCard} from "@l10n_br_payment_gateway/js/card_form.esm";
import {_t} from "@web/core/l10n/translation";
import paymentForm from "@payment/js/payment_form";

paymentForm.include({
    /**
     * @override
     */
    async _prepareInlineForm(
        providerId,
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        flow
    ) {
        if (providerCode !== "asaas") {
            await this._super(...arguments);
            return;
        }
        if (flow === "token") {
            return;
        }
        this._setPaymentFlow("direct");
    },

    /**
     * Check the card before a transaction is created for it.
     *
     * @override
     */
    async _initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (providerCode !== "asaas" || flow === "token") {
            await this._super(...arguments);
            return;
        }
        const error = this._asaasCheckCard(this._asaasReadCard());
        if (error) {
            this._displayErrorDialog(_t("Incorrect payment details"), error);
            this._enableButton();
            return;
        }
        await this._super(...arguments);
    },

    /**
     * Send the card to the server, which charges it, and follow the result.
     *
     * @override
     */
    async _processDirectFlow(
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        processingValues
    ) {
        if (providerCode !== "asaas") {
            await this._super(...arguments);
            return;
        }
        try {
            const result = await rpc("/payment/asaas/pay", {
                reference: processingValues.reference,
                converted_amount: processingValues.converted_amount,
                currency_id: processingValues.currency_id,
                partner_id: processingValues.partner_id,
                access_token: processingValues.access_token,
                card: this._asaasReadCard(),
                device_info: this._asaasGetDeviceInfo(),
            });
            if (result.error) {
                this._displayErrorDialog(_t("Payment processing failed"), result.error);
                this._enableButton();
                return;
            }
            // With a challenge the payer goes to the issuing bank, which sends the
            // payer to the status page afterwards.
            window.location = result.challenge_url || "/payment/status";
        } catch (error) {
            const message =
                error instanceof RPCError ? error.data.message : error.message;
            this._displayErrorDialog(_t("Payment processing failed"), message);
            this._enableButton();
        }
    },

    _asaasReadCard() {
        const radio = this.el.querySelector('input[name="o_payment_radio"]:checked');
        return readCard(this._getInlineForm(radio));
    },

    _asaasCheckCard(card) {
        if (!luhnValid(card.number)) {
            return _t("The card number is not valid.");
        }
        if (!card.holder) {
            return _t("Fill in the name on the card.");
        }
        const month = parseInt(card.expMonth, 10);
        if (!(month >= 1 && month <= 12) || card.expYear.length !== 4) {
            return _t("The expiry date is not valid.");
        }
        if (!/^\d{3,4}$/.test(card.cvv)) {
            return _t("The security code is not valid.");
        }
        return "";
    },

    _asaasGetDeviceInfo() {
        return {
            colorDepth: window.screen.colorDepth,
            screenHeight: window.screen.height,
            screenWidth: window.screen.width,
            // Asaas wants hours, with the sign of the UTC offset (UTC-3 is -3).
            timeZoneOffset: Math.round(-new Date().getTimezoneOffset() / 60),
            language: navigator.language,
            userAgent: navigator.userAgent,
        };
    },
});
