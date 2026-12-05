/* Copyright 2026 KMEE
   License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */

import BoletoCopy from "@l10n_br_payment/js/boleto_copy.esm";
import publicWidget from "@web/legacy/js/public/public_widget";

// Copy buttons of the "How to pay" card of the payment status page.
publicWidget.registry.L10nBrPaymentInstructions = BoletoCopy.extend({
    selector: ".o_l10n_br_payment_instructions",
});

const BRANDS = [
    [
        "elo",
        /^(4011|4312|4389|4514|4576|5041|5066|5067|509|6277|6362|6363|650|6516|6550)/,
    ],
    ["hipercard", /^(606282|3841)/],
    ["amex", /^3[47]/],
    ["diners", /^3(0[0-5]|[68])/],
    ["visa", /^4/],
    ["mastercard", /^(5[1-5]|2[2-7])/],
];

/**
 * Brand of a card number, by its first digits.
 *
 * @param {String} number
 * @returns {String} The brand code, or an empty string.
 */
export function detectBrand(number) {
    const value = (number || "").replace(/\D/g, "");
    const match = BRANDS.find(([, pattern]) => pattern.test(value));
    return match ? match[0] : "";
}

/**
 * Whether a card number passes the Luhn check.
 *
 * @param {String} number
 * @returns {Boolean}
 */
export function luhnValid(number) {
    const value = (number || "").replace(/\D/g, "");
    if (value.length < 12) {
        return false;
    }
    let sum = 0;
    for (let index = 0; index < value.length; index++) {
        let digit = Number(value[value.length - 1 - index]);
        if (index % 2 === 1) {
            digit *= 2;
            if (digit > 9) {
                digit -= 9;
            }
        }
        sum += digit;
    }
    return sum % 10 === 0;
}

/**
 * Read the card fields of an inline form.
 *
 * @param {HTMLElement} root The inline form of the payment option.
 * @returns {Object} number, holder, expMonth, expYear (four digits), cvv, brand.
 */
export function readCard(root) {
    const value = (name) => root.querySelector(`[name="${name}"]`)?.value?.trim() || "";
    const number = value("card_number").replace(/\D/g, "");
    const [month = "", year = ""] = value("card_expiry").split("/");
    const shortYear = year.trim();
    return {
        number,
        holder: value("card_holder"),
        expMonth: month.trim().padStart(2, "0"),
        expYear: shortYear.length === 2 ? `20${shortYear}` : shortYear,
        cvv: value("card_cvv"),
        brand: detectBrand(number),
    };
}
