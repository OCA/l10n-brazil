/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */

/* global window, document, setTimeout, clearTimeout */

import {RPCError, rpc} from "@web/core/network/rpc";
import {luhnValid, readCard} from "@l10n_br_payment_gateway/js/card_form.esm";
import {_t} from "@web/core/l10n/translation";
import paymentForm from "@payment/js/payment_form";

const NO_CARD_METHODS = ["pix", "boleto"];
const AUTHENTICATION_TIMEOUT = 120000;

paymentForm.include({
    // #=== DOM MANIPULATION ===#

    /**
     * Getnet charges through the server: the payment flow is direct.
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
        if (providerCode !== "getnet") {
            this._super(...arguments);
            return;
        }
        if (flow === "token") {
            return;
        }
        this._setPaymentFlow("direct");
    },

    // #=== PAYMENT FLOW ===#

    /**
     * Send the card (or nothing, for Pix and boleto) to the server, which
     * tokenizes it and asks Getnet for the payment.
     *
     * @override
     */
    async _processDirectFlow(
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        processingValues
    ) {
        if (providerCode !== "getnet") {
            this._super(...arguments);
            return;
        }
        const params = {
            reference: processingValues.reference,
            converted_amount: processingValues.converted_amount,
            currency_id: processingValues.currency_id,
            partner_id: processingValues.partner_id,
            access_token: processingValues.access_token,
        };
        const radio = this.el.querySelector('input[name="o_payment_radio"]:checked');
        const inlineForm = this._getInlineForm(radio);
        if (!NO_CARD_METHODS.includes(paymentMethodCode)) {
            const card = readCard(inlineForm);
            if (
                !luhnValid(card.number) ||
                !card.cvv ||
                !card.expMonth ||
                !card.expYear
            ) {
                this._displayErrorDialog(
                    _t("Incorrect payment details"),
                    _t("Check the card number, the expiry date and the security code.")
                );
                this._enableButton();
                return;
            }
            params.card = {
                number: card.number,
                holder: card.holder,
                exp_month: card.expMonth,
                exp_year: card.expYear,
                cvv: card.cvv,
                brand: card.brand,
            };
            params.authentication = await this._getnetAuthenticate(inlineForm);
        }
        try {
            const result = await rpc("/payment/getnet/payment", params);
            window.location = result.challenge_url || "/payment/status";
        } catch (error) {
            if (error instanceof RPCError) {
                this._displayErrorDialog(
                    _t("Payment processing failed"),
                    error.data.message
                );
                this._enableButton();
                return;
            }
            throw error;
        }
    },

    // #=== 3DS ===#

    /**
     * Run the 3DS script of Getnet, when the provider is set with one. The
     * names of the answer follow the 3DS Getnet manual; not validated in the
     * sandbox.
     *
     * @private
     * @param {HTMLElement} inlineForm
     * @returns {Promise<Object|null>} eci, ucaf, xid, tdsver, tdsdsxid or null.
     */
    async _getnetAuthenticate(inlineForm) {
        const container = inlineForm.querySelector(".o_getnet_inline_form");
        const scriptUrl = container?.dataset.getnet3dsScript;
        if (!scriptUrl) {
            return null;
        }
        this._getnetSetHiddenInputs(container);
        try {
            await new Promise((resolve, reject) => {
                const script = document.createElement("script");
                script.src = scriptUrl;
                script.onload = resolve;
                script.onerror = reject;
                document.head.appendChild(script);
            });
        } catch {
            return null;
        }
        if (!window.GN3DS) {
            return null;
        }
        return new Promise((resolve) => {
            const timer = setTimeout(() => resolve(null), AUTHENTICATION_TIMEOUT);
            window.GN3DS.authentication((response) => {
                clearTimeout(timer);
                resolve(this._getnetParseAuthentication(response));
            });
        });
    },

    _getnetSetHiddenInputs(container) {
        const fields = {
            gn3ds_merchantBackEndUrl: container.dataset.getnet3dsBackend || "",
            gn3ds_environment: container.dataset.getnetEnvironment || "SDB",
            gn3ds_debug: "false",
            gn3ds_frameworkModal: "default",
        };
        for (const [name, value] of Object.entries(fields)) {
            let input = container.querySelector(`input[name="${name}"]`);
            if (!input) {
                input = document.createElement("input");
                input.type = "hidden";
                input.name = name;
                input.id = name;
                input.className = name;
                container.appendChild(input);
            }
            input.value = value;
        }
    },

    _getnetParseAuthentication(response) {
        const info = response?.consumerAuthenticationInformation;
        if (!info?.eci) {
            return null;
        }
        return {
            eci: info.eci,
            ucaf: info.ucaf || info.ucafAuthenticationData,
            xid: info.xid,
            tdsver: info.specificationVersion
                ? String(info.specificationVersion).charAt(0)
                : undefined,
            tdsdsxid: info.directoryServerTransactionId,
        };
    },
});
