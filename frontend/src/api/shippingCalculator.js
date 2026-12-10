import { shippingCalculatorClient } from './clients'

export async function getShippingCalculatorBundle() {
  const response = await shippingCalculatorClient.get('/bundle', { showLoading: false, suppressToast: true })
  return response.data
}
