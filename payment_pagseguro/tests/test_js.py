# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestPagseguroJs(HttpCase):
    def test_3ds_authentication_with_and_without_challenge(self):
        """The SDK of PagBank is replaced by a stub that answers like it does:
        straight away (no challenge) or after the payer solved the challenge."""
        code = """
            (async () => {
                try {
                    const publicWidget = odoo.loader.modules.get(
                        "@web/legacy/js/public/public_widget"
                    )[Symbol.for("default")];
                    const form = publicWidget.registry.PaymentForm.prototype;
                    const data = {
                        customer: {name: "Maria Souza"},
                        amount: {value: 10000, currency: "BRL"},
                        billingAddress: {},
                        installments: 3,
                    };
                    const authenticate = async (mode, behaviour) => {
                        window.PagSeguro = {
                            setUp: (options) => (window.pagseguroSetUp = options),
                            authenticate3DS: (request) => {
                                window.pagseguroRequest = request;
                                return behaviour();
                            },
                        };
                        try {
                            return {
                                id: await form._pagseguroAuthenticate.call(
                                    {},
                                    {mode, session: "SESSION", env: "SANDBOX", data},
                                    "ENC"
                                ),
                            };
                        } catch (error) {
                            return {error: error.message};
                        }
                    };
                    const check = (condition, message) => {
                        if (!condition) {
                            throw new Error(message);
                        }
                    };
                    const completed = (id) => ({
                        status: "AUTH_FLOW_COMPLETED",
                        authenticationStatus: "AUTHENTICATED",
                        id,
                    });
                    let result = await authenticate("optional", async () =>
                        completed("3DS_1")
                    );
                    check(result.id === "3DS_1", "no challenge");
                    check(window.pagseguroSetUp.session === "SESSION", "session");
                    check(window.pagseguroSetUp.env === "SANDBOX", "env");
                    const request = window.pagseguroRequest.data;
                    check(request.paymentMethod.installments === 3, "installments");
                    check(request.paymentMethod.card.encrypted === "ENC", "card");
                    check(request.paymentMethod.type === "CREDIT_CARD", "type");
                    check(request.dataOnly === false, "dataOnly");
                    result = await authenticate(
                        "required",
                        () =>
                            new Promise((resolve) =>
                                setTimeout(() => resolve(completed("3DS_2")), 300)
                            )
                    );
                    check(result.id === "3DS_2", "challenge");
                    const unsupported = async () => ({status: "AUTH_NOT_SUPPORTED"});
                    result = await authenticate("optional", unsupported);
                    check(result.id === null, "optional, not supported");
                    result = await authenticate("required", unsupported);
                    check(result.error, "required, not supported");
                    result = await authenticate("optional", async () => ({
                        status: "CHANGE_PAYMENT_METHOD",
                    }));
                    check(result.error, "denied");
                    const failing = async () => {
                        throw new Error("sdk");
                    };
                    result = await authenticate("optional", failing);
                    check(result.id === null, "optional, sdk error");
                    result = await authenticate("required", failing);
                    check(result.error, "required, sdk error");
                    console.log("test successful");
                } catch (error) {
                    console.error("test failed: " + error.message);
                }
            })();
        """
        ready = (
            "Boolean(odoo.loader.modules.get('@payment/js/payment_form') && "
            "odoo.loader.modules.get('@payment_pagseguro/js/payment_form.esm'))"
        )
        self.browser_js("/web/login", code, ready=ready, timeout=120)
