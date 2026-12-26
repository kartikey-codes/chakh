// The parts that feel like a phone: a buzz, and order notifications. The rest of the app doesn't know where it runs.
import { Capacitor } from "@capacitor/core";
import { Haptics, ImpactStyle, NotificationType } from "@capacitor/haptics";
import { LocalNotifications } from "@capacitor/local-notifications";
import { api } from "./api";
import type { Order } from "./types";

const IS_APP = Capacitor.isNativePlatform();
const quietly = () => {}; // a missing buzz or notification must never break an order

/** A light tap, for adding and removing dishes. Phones without vibration ignore it. */
export const buzz = () => void Haptics.impact({ style: ImpactStyle.Light }).catch(quietly);

const NEWS: Record<string, string> = {
  OUT_FOR_DELIVERY: "Your food is on its way",
  DELIVERED: "Your food is here. Enjoy!",
};

/** Android wants a number for each notification, so make one from the order number. */
function notificationIds(orderId: string): Record<string, number> {
  const base = parseInt(orderId.slice(-6), 16) * 2;
  return Object.fromEntries(Object.keys(NEWS).map((status, i) => [status, base + i]));
}

/** Buzz, then ask the phone to show the news at the right times, even if the app is closed by then. */
export async function orderPlaced(order: Order) {
  Haptics.notification({ type: NotificationType.Success }).catch(quietly);
  if (!IS_APP) return;
  try {
    if ((await LocalNotifications.requestPermissions()).display !== "granted") return;
    const ids = notificationIds(order.order_id);
    const notifications = (await api.schedule(order.order_id))
      .filter((step) => step.status in NEWS)
      .map((step) => ({
        id: ids[step.status],
        title: NEWS[step.status],
        body: `${order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")} from ${order.restaurant_name}`,
        schedule: { at: new Date(step.at), allowWhileIdle: true },
        isExactNotification: false, // exact times would send people to a settings page first
        extra: { orderId: order.order_id },
      }));
    if (notifications.length) await LocalNotifications.schedule({ notifications });
  } catch {
    quietly();
  }
}

export function orderCancelled(orderId: string) {
  if (!IS_APP) return;
  const notifications = Object.values(notificationIds(orderId)).map((id) => ({ id }));
  LocalNotifications.cancel({ notifications }).catch(quietly);
}

/** Someone else may use the phone next. */
export async function forgetNotifications() {
  if (!IS_APP) return;
  try {
    const { notifications } = await LocalNotifications.getPending();
    if (notifications.length) await LocalNotifications.cancel({ notifications });
  } catch {
    quietly();
  }
}

// Tapping a notification opens its order.
if (IS_APP) {
  LocalNotifications.addListener("localNotificationActionPerformed", ({ notification }) => {
    location.hash = `#/orders/${notification.extra.orderId}`;
  });
}
