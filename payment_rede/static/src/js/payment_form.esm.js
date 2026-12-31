/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */

/* global window, navigator */

import {RPCError, rpc} from "@web/core/network/rpc";
import {luhnValid, readCard} from "@l10n_br_payment_gateway/js/card_form.esm";
import {_t} from "@web/core/l10n/translation";
import paymentForm from "@payment/js/payment_form";

paymentForm.include({
    /**
     * Rede takes the card on the server, in the same request that charges it.
     *
     * @override
     */
    async _prepareInlineForm(
        providerId,
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        flow
    ) {
        if (providerCode !== "rede") {
            await this._super(...arguments);
            return;
        }
        if (flow === "token") {
            return;
        }
        this._setPaymentFlow("direct");
    },

    /**
     * @override
     */
    async _initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (
            providerCode !== "rede" ||
            flow === "token" ||
            paymentMethodCode === "pix"
        ) {
            await this._super(...arguments);
            return;
        }
        const radio = this.el.querySelector('input[name="o_payment_radio"]:checked');
        const error = this._redeCardError(readCard(this._getInlineForm(radio)));
        if (error) {
            this._displayErrorDialog(_t("Payment processing failed"), error);
            this._enableButton();
            return;
        }
        await this._super(...arguments);
    },

    /**
     * Send the card, or ask for the Pix, then go where Rede says.
     *
     * @override
     */
    async _processDirectFlow(
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        processingValues
    ) {
        if (providerCode !== "rede") {
            this._super(...arguments);
            return;
        }
        const params = {
            reference: processingValues.reference,
            partner_id: processingValues.partner_id,
            access_token: processingValues.access_token,
        };
        if (paymentMethodCode !== "pix") {
            const radio = this.el.querySelector(
                'input[name="o_payment_radio"]:checked'
            );
            params.card = readCard(this._getInlineForm(radio));
            params.browser = this._redeBrowserData();
        }
        try {
            const result = await rpc("/payment/rede/payment", params);
            window.location = result.redirect_url || "/payment/status";
        } catch (error) {
            if (error instanceof RPCError) {
                this._displayErrorDialog(
                    _t("Payment processing failed"),
                    error.data.message
                );
                this._enableButton();
            } else {
                return Promise.reject(error);
            }
        }
    },

    /**
     * @param {Object} card The card read from the form.
     * @returns {String} What is wrong with the card, or an empty string.
     */
    _redeCardError(card) {
        if (!luhnValid(card.number)) {
            return _t("The card number is not valid.");
        }
        if (!card.holder) {
            return _t("Fill in the name on the card.");
        }
        const month = parseInt(card.expMonth, 10);
        const year = parseInt(card.expYear, 10);
        const now = new Date();
        if (
            !(month >= 1 && month <= 12) ||
            !year ||
            year < now.getFullYear() ||
            (year === now.getFullYear() && month < now.getMonth() + 1)
        ) {
            return _t("The expiry date of the card is not valid.");
        }
        if (!/^\d{3,4}$/.test(card.cvv)) {
            return _t("The security code of the card is not valid.");
        }
        return "";
    },

    /**
     * The device data the 3DS authentication asks for.
     */
    _redeBrowserData() {
        return {
            colorDepth: window.screen.colorDepth,
            language: navigator.language,
            screenHeight: window.screen.height,
            screenWidth: window.screen.width,
            timeZoneOffset: Math.round(new Date().getTimezoneOffset() / 60),
            javaEnabled: false,
        };
    },
});
