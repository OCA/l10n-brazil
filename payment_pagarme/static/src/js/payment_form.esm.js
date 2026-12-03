/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */

/* global document, fetch, window */

import {RPCError, rpc} from "@web/core/network/rpc";
import {luhnValid, readCard} from "@l10n_br_payment_gateway/js/card_form.esm";
import {_t} from "@web/core/l10n/translation";
import paymentForm from "@payment/js/payment_form";

const CARD_CODES = ["card", "visa", "mastercard", "elo", "amex", "hipercard"];

paymentForm.include({
    /**
     * Card is the direct flow (tokenized in the browser); Pix and boleto are
     * issued by the server and stay in the redirect flow.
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
        if (providerCode !== "pagarme") {
            await this._super(...arguments);
            return;
        }
        if (flow === "token" || !CARD_CODES.includes(paymentMethodCode)) {
            this._setPaymentFlow("redirect");
            return;
        }
        this._setPaymentFlow("direct");
    },

    /**
     * @override
     */
    async _processDirectFlow(
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        processingValues
    ) {
        if (providerCode !== "pagarme") {
            await this._super(...arguments);
            return;
        }
        try {
            await this._pagarmePay(paymentOptionId, processingValues);
            window.location = "/payment/status";
        } catch (error) {
            const message =
                error instanceof RPCError ? error.data.message : error.message;
            this._displayErrorDialog(_t("Payment processing failed"), message);
            this._enableButton();
        }
    },

    async _pagarmePay(paymentOptionId, processingValues) {
        const radio = this.el.querySelector('input[name="o_payment_radio"]:checked');
        const inlineForm = this._getInlineForm(radio);
        const container = inlineForm.querySelector("[name='o_pagarme_inline_form']");
        const values = JSON.parse(container.dataset.pagarmeValues);
        const card = readCard(inlineForm);
        if (!luhnValid(card.number) || !card.holder || !card.expMonth || !card.cvv) {
            throw new Error(_t("Check the card data."));
        }
        let tdsResult = null;
        if (values.tds_mode !== "off") {
            tdsResult = await this._pagarmeAuthenticate(
                values,
                card,
                container,
                processingValues
            );
        }
        const cardToken = await this._pagarmeTokenize(values, card);
        await rpc("/payment/pagarme/payment", {
            reference: processingValues.reference,
            access_token: processingValues.access_token,
            card_token: cardToken,
            tds_result: tdsResult,
        });
    },

    /**
     * The card goes to Pagar.me with the public key and comes back as a token:
     * the server never sees the number.
     */
    async _pagarmeTokenize(values, card) {
        const response = await fetch(
            `${values.api_url}/tokens?appId=${encodeURIComponent(values.public_key)}`,
            {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({
                    type: "card",
                    card: {
                        number: card.number,
                        holder_name: card.holder,
                        exp_month: card.expMonth,
                        exp_year: card.expYear,
                        cvv: card.cvv,
                    },
                }),
            }
        );
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.id) {
            throw new Error(data.message || _t("The card was not accepted."));
        }
        return data.id;
    },

    /**
     * 3DS 2.x of Stone: frictionless when the issuer allows, otherwise the
     * challenge opens in the iframe of the library.
     */
    async _pagarmeAuthenticate(values, card, container, processingValues) {
        await this._pagarmeLoadLibrary(values.tds_library_url);
        const {token} = await rpc("/payment/pagarme/tds_token", {
            reference: processingValues.reference,
            access_token: processingValues.access_token,
        });
        const order = JSON.parse(JSON.stringify(processingValues.tds_order));
        Object.assign(order.payments[0].credit_card.card, {
            number: card.number,
            holder_name: card.holder,
            exp_month: Number(card.expMonth),
            exp_year: Number(card.expYear),
        });
        const results = await window.TDS.init(
            {
                token,
                tds_method_container_element: container.querySelector(
                    "[name='o_pagarme_tds_method']"
                ),
                challenge_container_element: container.querySelector(
                    "[name='o_pagarme_tds_challenge']"
                ),
                use_default_challenge_iframe_style: true,
                challenge_window_size: "03",
            },
            order
        );
        return results && results[0] ? results[0] : null;
    },

    _pagarmeLoadLibrary(url) {
        if (window.TDS) {
            return Promise.resolve();
        }
        return new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = url;
            script.onload = resolve;
            script.onerror = () => reject(new Error(_t("3D Secure is unavailable.")));
            document.head.appendChild(script);
        });
    },
});
