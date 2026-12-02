
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer


class LeadNotificationConsumer(AsyncJsonWebsocketConsumer):

    async def connect(self):

        user = self.scope.get("user")

        if not user or not user.is_authenticated:
            await self.close()
            return

        self.group_name = f"lead_notifications_{user.id}"

        await self.channel_layer.group_add(
            self.group_name,
            self.channel_name
        )

        await self.accept()

        await self.send_json({
            "type": "connection",
            "message": "Connected to lead notifications"
        })

        # Sync today's follow-up notifications & arm exact 5-min WebSocket timers (no scheduler needed)
        from leads.notifications import sync_user_followup_notifications
        await database_sync_to_async(sync_user_followup_notifications)(user)

    async def disconnect(self, close_code):

        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name
            )

    async def notification_message(self, event):

        await self.send_json({
            "type": "notification",
            "data": event["data"]
        })
