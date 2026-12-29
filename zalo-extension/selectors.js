// Bộ selector mặc định cho chat.zalo.me. Mỗi mục là danh sách ứng viên, thử lần lượt.
// Có thể ghi đè từ server: file zalo-group-monitor/data/selectors.json (không cần cài lại tiện ích).
// Các giá trị dưới đây là phỏng đoán ban đầu — sẽ hiệu chỉnh bằng dữ liệu nút "Chẩn đoán".
const ZTT_DEFAULT_SELECTORS = {
  // vùng cuộn chứa tin nhắn. Trang thật (28/12): #messageViewScroll KHÔNG cuộn (overflow visible);
  // phần tử cuộn là #messageViewContainer > .transform-gpu (overflow:scroll), chứa #messageViewScroll bên trong
  messageScroll: ["#messageViewContainer > .transform-gpu", "#messageViewContainer .transform-gpu", "#messageViewScroll", "#messageView", "[data-id='div_Msg_List']", ".chat-box-message", ".message-view"],
  // mỗi tin nhắn
  // đã xác nhận trên trang thật 28/12: mỗi tin là div#bb_msg_id_<số> (data-component="bubble-message")
  message: ["[id^='bb_msg_id_']", ".message-frame", ".chat-item"],
  // tin của chính mình (selector áp lên tin nhắn hoặc tổ tiên của nó)
  selfMessage: [".me", ".chat-item.me", ".floating-menu-wrapper--me", "[data-id^='div_SentMsg']", ".message-self"],
  senderName: [".message-sender-name-content", ".card-sender-name", ".sender-name", ".chat-message-sender"],
  // khung chữ đầy đủ (có cả tên được tag); ".text" chỉ là từng mảnh chữ nên để cuối
  // tin dạng link (data-id ..._Msg_Link): chữ nằm trong .link-message__text-wrapper, KHÔNG lấy tiêu đề/mô tả của thẻ xem trước
  text: ["[data-id$='Msg_Text']", "[data-id$='Msg_Link'] .link-message__text-wrapper", ".link-message__text-wrapper", ".text-message__container", "[data-component='text-container']", ".text"],
  time: [".card-send-time__sendTime", ".send-time", ".chat-message-time", "time"],
  linkTitle: [".link-message__link-title"],
  mention: [".mention-name", ".mention", "[data-mention]", "span[data-uid]"],
  fileName: [".file-message__name", "[data-id*='Msg_File'] .truncate", ".file-name"],
  fileSize: [".file-message__size", ".file-size"],
  // vạch ngày giữa các tin: "Hôm nay", "T6 18/12/2026"; và vạch khoảng thời gian "16:16  18/12/2026", "09:29  Hôm nay"
  dateSeparator: [".chat-date", ".date-divider", ".time-divider", "[data-id*='Date']"],
  // tiêu đề cuộc trò chuyện đang mở
  threadTitle: ["#header .header-title", ".header-title", "[data-id='div_ThrdHdr_Name']", "#header .title", "header .truncate"],
  // danh sách cuộc trò chuyện bên trái
  convList: ["#conversationList", ".conv-list", "[data-id='div_TabMsg_ThrdList']", "#contact-search-list"],
  convItem: [".msg-item", "[data-id^='div_TabMsg_ThrdCh']", ".conv-item"],
  convItemName: [".conv-item-title__name .truncate", ".conv-item-title__name", ".truncate", ".name"],
  convUnread: [".unread-red-dot", ".z-noti-badge", ".conv-unread", ".badge", "[class*='unread']"]
};
