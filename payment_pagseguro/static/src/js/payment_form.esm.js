/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */
/* global PagSeguro */

import {RPCError, rpc} from "@web/core/network/rpc";
import {luhnValid, readCard} from "@l10n_br_payment_gateway/js/card_form.esm";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {loadJS} from "@web/core/assets";
import paymentForm from "@payment/js/payment_form";

const SDK_URL =
    "https://assets.pagseguro.com.br/checkout-sdk-js/rc/dist/browser/pagseguro.min.js";

class PagseguroError extends Error {}

paymentForm.include({
    /**
     * Every PagBank payment method (card, Pix, boleto) is paid in the page.
     *
     * @override
     */
    async _prepareInlineForm(providerId, providerCode) {
        if (providerCode !== "pagseguro") {
            await this._super(...arguments);
            return;
        }
        this._setPaymentFlow("direct");
    },

    /**
     * Check the card fields before the transaction is created.
     *
     * @override
     */
    async _initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode) {
        if (providerCode !== "pagseguro" || paymentMethodCode !== "card") {
            await this._super(...arguments);
            return;
        }
        const card = this._pagseguroReadCard();
        const valid =
            luhnValid(card.number) &&
            card.holder &&
            /^\d{2}$/.test(card.expMonth) &&
            /^\d{4}$/.test(card.expYear) &&
            card.cvv;
        if (!valid) {
            this._displayErrorDialog(
                _t("Incorrect Payment Details"),
                _t("Please verify the card details and try again.")
            );
            this._enableButton();
            return;
        }
        await this._super(...arguments);
    },

    /**
     * Encrypt the card, authenticate the holder when asked to, and send it all.
     *
     * @override
     */
    async _processDirectFlow(
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        processingValues
    ) {
        if (providerCode !== "pagseguro") {
            await this._super(...arguments);
            return;
        }
        const params = {
            reference: processingValues.reference,
            partner_id: processingValues.partner_id,
            access_token: processingValues.access_token,
        };
        try {
            if (paymentMethodCode === "card") {
                Object.assign(
                    params,
                    await this._pagseguroCardParams(processingValues)
                );
            }
            await rpc("/payment/pagseguro/payment", params);
            browser.location.assign("/payment/status");
        } catch (error) {
            if (error instanceof RPCError) {
                this._displayErrorDialog(
                    _t("Payment processing failed"),
                    error.data.message
                );
            } else if (error instanceof PagseguroError) {
                this._displayErrorDialog(
                    _t("Payment processing failed"),
                    error.message
                );
            } else {
                this._enableButton();
                throw error;
            }
            this._enableButton();
        }
    },

    _pagseguroReadCard() {
        const radio = this.el.querySelector('input[name="o_payment_radio"]:checked');
        return readCard(this._getInlineForm(radio));
    },

    /**
     * @returns {Object} The encrypted card and, when the holder was authenticated,
     *      the id of the authentication.
     */
    async _pagseguroCardParams(processingValues) {
        const card = this._pagseguroReadCard();
        await loadJS(SDK_URL);
        const encrypted = PagSeguro.encryptCard({
            publicKey: processingValues.pagseguro_public_key,
            holder: card.holder,
            number: card.number,
            expMonth: card.expMonth,
            expYear: card.expYear,
            securityCode: card.cvv,
        });
        if (encrypted.hasErrors) {
            throw new PagseguroError(
                _t("Please verify the card details and try again.") +
                    " " +
                    encrypted.errors.map((error) => error.code).join(" ")
            );
        }
        const params = {
            encrypted_card: encrypted.encryptedCard,
            card_holder: card.holder,
        };
        const threeDS = processingValues.pagseguro_3ds;
        if (threeDS) {
            const authenticationId = await this._pagseguroAuthenticate(
                threeDS,
                encrypted.encryptedCard
            );
            if (authenticationId) {
                params.authentication_id = authenticationId;
            }
        }
        return params;
    },

    /**
     * 3D Secure by the PagBank SDK. The challenge, when the issuer asks for one,
     * is shown by the SDK, and the promise ends after it.
     *
     * @returns {String|null} The id of the authentication, null to go on without.
     */
    async _pagseguroAuthenticate(threeDS, encryptedCard) {
        const required = threeDS.mode === "required";
        const failure = () =>
            new PagseguroError(
                _t("The card holder could not be authenticated. Try another card.")
            );
        let result = null;
        try {
            PagSeguro.setUp({session: threeDS.session, env: threeDS.env});
            result = await PagSeguro.authenticate3DS({
                data: {
                    customer: threeDS.data.customer,
                    paymentMethod: {
                        type: "CREDIT_CARD",
                        installments: threeDS.data.installments,
                        card: {encrypted: encryptedCard},
                    },
                    amount: threeDS.data.amount,
                    billingAddress: threeDS.data.billingAddress,
                    dataOnly: false,
                },
            });
        } catch {
            if (required) {
                throw failure();
            }
            return null;
        }
        if (result.status === "AUTH_FLOW_COMPLETED") {
            return result.id;
        }
        // CHANGE_PAYMENT_METHOD: PagBank denied the authentication.
        if (required || result.status === "CHANGE_PAYMENT_METHOD") {
            throw failure();
        }
        // AUTH_NOT_SUPPORTED: the card is not in the program, pay without.
        return null;
    },
});
