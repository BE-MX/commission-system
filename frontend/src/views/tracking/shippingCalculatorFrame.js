export const SHIPPING_CALCULATOR_URL = 'https://fee.leshine.cloud/'
const shippingCalculatorOrigin = new URL(SHIPPING_CALCULATOR_URL).origin

export function isShippingCalculatorReady(event, frameWindow) {
  return !!frameWindow && event.origin === shippingCalculatorOrigin
    && event.source === frameWindow && event.data === 'shipping-calculator:ready'
}
