"""In-memory fake of TelegramAPI used by tests and the offline demo."""


class FakeTelegramAPI:
    def __init__(self):
        self.calls = []
        self._next_message_id = 1

    def _new_id(self):
        mid = self._next_message_id
        self._next_message_id += 1
        return mid

    def send_message(self, chat_id, text, keyboard=None):
        mid = self._new_id()
        self.calls.append(
            {"method": "sendMessage", "chat_id": chat_id, "message_id": mid, "text": text, "keyboard": keyboard}
        )
        return {"message_id": mid, "chat": {"id": chat_id}}

    def edit_message_text(self, chat_id, message_id, text, keyboard=None):
        self.calls.append(
            {"method": "editMessageText", "chat_id": chat_id, "message_id": message_id, "text": text, "keyboard": keyboard}
        )
        return {"message_id": message_id, "chat": {"id": chat_id}}

    def answer_callback_query(self, callback_query_id, text=None, show_alert=False):
        self.calls.append(
            {"method": "answerCallbackQuery", "callback_query_id": callback_query_id, "text": text, "show_alert": show_alert}
        )
        return True

    def send_document(self, chat_id, filename, content, caption=None):
        mid = self._new_id()
        self.calls.append(
            {"method": "sendDocument", "chat_id": chat_id, "message_id": mid, "filename": filename, "content": content, "caption": caption}
        )
        return {"message_id": mid, "chat": {"id": chat_id}}
