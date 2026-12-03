/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */

/* global window, document, setTimeout, clearTimeout */

import {RPCError, rpc} from "@web/core/network/rpc";
import {
    detectBrand,
    luhnValid,
    readCard,
} from "@l10n_br_payment_gateway/js/card_form.esm";
import {_t} from "@web/core/l10n/translation";
import paymentForm from "@payment/js/payment_form";

// Brands that Cielo only takes in a single installment.
const SINGLE_INSTALLMENT_BRANDS = ["diners", "discover", "jcb"];
const MPI_TIMEOUT = 20000;

paymentForm.include({
    cieloMpiReady: undefined,
    cieloMpiPending: undefined,

    // #=== DOM MANIPULATION ===#

    /**
     * Cielo takes every payment method (card, Pix, boleto) in the direct flow: the
     * server issues the Pix or the boleto when the transaction is created, and
     * sends the card to Cielo.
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
        if (providerCode !== "cielo") {
            await this._super(...arguments);
            return;
        }
        if (flow === "token") {
            // Tokens are handled by the generic flow.
            return;
        }
        this._setPaymentFlow("direct");
    },

    // #=== PAYMENT FLOW ===#

    /**
     * Check the card fields before the transaction is created.
     *
     * @override
     */
    async _initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (
            providerCode !== "cielo" ||
            flow === "token" ||
            this._cieloIsCharge(paymentMethodCode)
        ) {
            await this._super(...arguments);
            return;
        }
        const error = this._cieloValidateCard(this._cieloGetCard());
        if (error) {
            this._displayErrorDialog(_t("Payment processing failed"), error);
            this._enableButton();
            return;
        }
        await this._super(...arguments);
    },

    /**
     * Pix and boleto are already issued: show the status page, which says how to pay.
     * A card goes through 3DS when the provider asks for it, then to Cielo.
     *
     * @override
     */
    async _processDirectFlow(
        providerCode,
        paymentOptionId,
        paymentMethodCode,
        processingValues
    ) {
        if (providerCode !== "cielo") {
            this._super(...arguments);
            return;
        }
        if (this._cieloIsCharge(paymentMethodCode)) {
            window.location = "/payment/status";
            return;
        }
        const card = this._cieloGetCard();
        try {
            const externalAuthentication = this._cieloFormValues().three_ds
                ? await this._cieloAuthenticate(processingValues, card)
                : null;
            await rpc("/payment/cielo/payment", {
                reference: processingValues.reference,
                partner_id: processingValues.partner_id,
                access_token: processingValues.access_token,
                card_data: {
                    card_number: card.number,
                    card_holder: card.holder,
                    card_expiry: `${card.expMonth}/${card.expYear}`,
                    card_verification_code: card.cvv,
                },
                external_authentication: externalAuthentication,
            });
            window.location = "/payment/status";
        } catch (error) {
            if (error instanceof RPCError) {
                this._displayErrorDialog(
                    _t("Payment processing failed"),
                    error.data.message
                );
            } else {
                this._displayErrorDialog(
                    _t("Payment processing failed"),
                    error.message || String(error)
                );
            }
            this._enableButton();
        }
    },

    // #=== CARD ===#

    _cieloIsCharge(paymentMethodCode) {
        return ["pix", "boleto"].includes(paymentMethodCode);
    },

    _cieloGetInlineForm() {
        const radio = this.el.querySelector('input[name="o_payment_radio"]:checked');
        return this._getInlineForm(radio);
    },

    _cieloFormValues() {
        const form = this._cieloGetInlineForm()?.querySelector('[name="o_cielo_form"]');
        return JSON.parse(form?.dataset.cieloInlineFormValues || "{}");
    },

    _cieloGetCard() {
        return readCard(this._cieloGetInlineForm());
    },

    /**
     * @returns {String} The message to show, or an empty string when the card is fine.
     */
    _cieloValidateCard(card) {
        if (!luhnValid(card.number)) {
            return _t("The card number is not valid.");
        }
        if (!card.holder) {
            return _t("Fill in the name on the card.");
        }
        if (!/^(0[1-9]|1[0-2])$/.test(card.expMonth) || card.expYear.length !== 4) {
            return _t("The expiry date of the card is not valid.");
        }
        if (!/^\d{3,4}$/.test(card.cvv)) {
            return _t("The security code of the card is not valid.");
        }
        const installments = this._getSelectedInstallments();
        if (
            installments > 1 &&
            SINGLE_INSTALLMENT_BRANDS.includes(detectBrand(card.number))
        ) {
            return _t("This card can only be paid in a single installment.");
        }
        return "";
    },

    // #=== 3DS ===#

    /**
     * Authenticate the card with the 3DS script of Cielo (MPI v2.1).
     *
     * @returns {Promise<Object>} What the script returned, to be sent along with the
     *   payment. The server decides whether a payment without authentication goes on.
     */
    async _cieloAuthenticate(processingValues, card) {
        const params = await rpc("/payment/cielo/3ds_params", {
            reference: processingValues.reference,
            partner_id: processingValues.partner_id,
            access_token: processingValues.access_token,
        });
        const values = {
            ...params.fields,
            bpmpi_cardnumber: card.number,
            bpmpi_cardexpirationmonth: card.expMonth,
            bpmpi_cardexpirationyear: card.expYear,
        };
        this._cieloFillMpiFields(values, params.access_token);
        await this._cieloLoadMpi(params);
        return new Promise((resolve, reject) => {
            const timer = setTimeout(
                () => reject(new Error(_t("The card authentication timed out."))),
                MPI_TIMEOUT * 6
            );
            this.cieloMpiPending = (outcome) => {
                clearTimeout(timer);
                resolve(outcome);
            };
            window.bpmpi_authenticate();
        });
    },

    /**
     * The script reads its inputs from the classes `bpmpi_*`.
     */
    _cieloFillMpiFields(values, accessToken) {
        let container = document.getElementById("o_cielo_mpi_fields");
        if (!container) {
            container = document.createElement("div");
            container.id = "o_cielo_mpi_fields";
            container.classList.add("d-none");
            document.body.appendChild(container);
        }
        const set = (cls, value) => {
            let input = container.querySelector(`input.${cls}`);
            if (!input) {
                input = document.createElement("input");
                input.type = "hidden";
                input.classList.add(cls);
                container.appendChild(input);
            }
            input.value = value;
        };
        for (const [cls, value] of Object.entries(values)) {
            set(cls, value);
        }
        // The script reads the token and removes the field: it is a single use.
        if (!this.cieloMpiReady) {
            set("bpmpi_accesstoken", accessToken);
        }
    },

    /**
     * Load the script once per page: a token takes ten initializations at most.
     */
    _cieloLoadMpi(params) {
        if (this.cieloMpiReady) {
            return this.cieloMpiReady;
        }
        const done = (name) => (data) => {
            const settle = this.cieloMpiPending;
            this.cieloMpiPending = undefined;
            if (settle) {
                settle({event: name, authenticated: name === "onSuccess", ...data});
            }
        };
        this.cieloMpiReady = new Promise((resolve, reject) => {
            const timer = setTimeout(() => {
                this.cieloMpiReady = undefined;
                reject(new Error(_t("The card authentication could not be loaded.")));
            }, MPI_TIMEOUT);
            window.bpmpi_config = () => ({
                onReady: () => {
                    clearTimeout(timer);
                    resolve();
                },
                onSuccess: done("onSuccess"),
                onFailure: done("onFailure"),
                onUnenrolled: done("onUnenrolled"),
                onDisabled: done("onDisabled"),
                onError: done("onError"),
                onUnsupportedBrand: done("onUnsupportedBrand"),
                Environment: params.environment,
                Debug: false,
            });
            const script = document.createElement("script");
            script.src = params.script_url;
            script.onerror = () => {
                clearTimeout(timer);
                this.cieloMpiReady = undefined;
                reject(new Error(_t("The card authentication could not be loaded.")));
            };
            document.head.appendChild(script);
        });
        return this.cieloMpiReady;
    },
});
