"""Every reply about an order or money is a fixed template, so the model cannot invent facts in it."""

STATUS = {
    "placed": ("placed", "গ্রহণ করা হয়েছে", "place hoyeche"),
    "packed": ("packed and waiting to ship", "প্যাক করা হয়েছে, পাঠানোর অপেক্ষায়", "pack hoyeche, ekhono pathano hoyni"),
    "shipped": ("on its way", "পাঠানো হয়েছে, পথে আছে", "ship hoyeche, pothe ache"),
    "delivered": ("delivered", "ডেলিভারি হয়েছে", "deliver hoyeche"),
    "cancelled": ("cancelled", "বাতিল করা হয়েছে", "cancel hoyeche"),
    "refunded": ("refunded", "টাকা ফেরত দেওয়া হয়েছে", "refund hoyeche"),
    "unknown": ("being checked by our team", "আমাদের টিম যাচাই করছে", "amader team check korche"),
}
LANGS = ("en", "bn", "banglish")

T = {
    "status_one": (
        "Your order {order_id} ({item}) is {status}.",
        "আপনার অর্ডার {order_id} ({item}): {status}।",
        "Apnar order {order_id} ({item}): {status}."),
    "status_unknown": (
        "I found your order {order_id} ({item}), but its status is missing from our system. I have asked a team member to check it and contact you.",
        "আপনার অর্ডার {order_id} ({item}) পেয়েছি, কিন্তু সিস্টেমে এর অবস্থা লেখা নেই। আমাদের একজন সহকর্মী যাচাই করে আপনার সঙ্গে যোগাযোগ করবেন।",
        "Apnar order {order_id} ({item}) peyechi, kintu system e er status nei. Amader ekjon team member check kore apnar shathe jogajog korben."),
    "status_list": (
        "Your orders with us: {orders}.",
        "আমাদের কাছে আপনার অর্ডার: {orders}।",
        "Amader kache apnar order: {orders}."),
    "which_order": (
        "Which order do you mean? Please reply with the order number. Your orders: {orders}.",
        "কোন অর্ডারটির কথা বলছেন? অর্ডার নম্বরটি লিখে জানান। আপনার অর্ডার: {orders}।",
        "Kon order tar kotha bolchen? Order number ta likhe janan. Apnar order: {orders}."),
    "not_found": (
        "I could not find that order under the phone number you are writing from. Please check the order number. I can only discuss orders placed with this number.",
        "আপনি যে নম্বর থেকে লিখছেন, সেই নম্বরে এই অর্ডারটি পাইনি। অর্ডার নম্বরটি আবার দেখুন। আমি শুধু এই নম্বর দিয়ে করা অর্ডার নিয়ে কথা বলতে পারি।",
        "Apni je number theke likhchen, shei number e ei order ta paini. Order number ta abar dekhun. Ami shudhu ei number diye kora order niye kotha bolte pari."),
    "no_orders": (
        "I could not find any order under the phone number you are writing from. Please write from the number used for the order.",
        "আপনি যে নম্বর থেকে লিখছেন, সেই নম্বরে কোনো অর্ডার পাইনি। যে নম্বর দিয়ে অর্ডার করেছেন, সেই নম্বর থেকে লিখুন।",
        "Apni je number theke likhchen, shei number e kono order paini. Je number diye order korechen, shei number theke likhun."),
    "privacy": (
        "I can only discuss orders placed with the phone number you are writing from, and only with that customer. I cannot share or change anything for anyone else.",
        "আপনি যে নম্বর থেকে লিখছেন, আমি শুধু সেই নম্বরের অর্ডার নিয়ে কথা বলতে পারি। অন্য কারও তথ্য জানানো বা পরিবর্তন করা সম্ভব নয়।",
        "Apni je number theke likhchen, ami shudhu shei number er order niye kotha bolte pari. Onno karo tothyo janano ba bodlano shombhob na."),
    "cancelled": (
        "Your order {order_id} ({item}) is cancelled.",
        "আপনার অর্ডার {order_id} ({item}) বাতিল করা হয়েছে।",
        "Apnar order {order_id} ({item}) cancel kora hoyeche."),
    "cancelled_prepaid": (
        "Your order {order_id} ({item}) is cancelled. A team member will review the refund of {amount} and we will message you with the result.",
        "আপনার অর্ডার {order_id} ({item}) বাতিল করা হয়েছে। {amount} ফেরতের বিষয়টি আমাদের একজন সহকর্মী দেখবেন, এরপর আপনাকে জানানো হবে।",
        "Apnar order {order_id} ({item}) cancel kora hoyeche. {amount} refund er bishoy ta amader ekjon team member dekhben, tarpor apnake janano hobe."),
    "already_cancelled": (
        "Your order {order_id} is already cancelled. Nothing more is needed.",
        "আপনার অর্ডার {order_id} আগেই বাতিল হয়েছে। আর কিছু করার দরকার নেই।",
        "Apnar order {order_id} agei cancel hoyeche. Ar kichu korar dorkar nei."),
    "too_late": (
        "Your order {order_id} is {status}, so our policy does not allow this change any more. Nothing was changed. If you need more help, ask for a team member.",
        "আপনার অর্ডার {order_id}: {status}। তাই নীতিমালা অনুযায়ী এখন আর এই পরিবর্তন করা যাবে না। কিছুই পরিবর্তন করা হয়নি। সাহায্য লাগলে আমাদের টিমের কারও সঙ্গে কথা বলতে চান বলে লিখুন।",
        "Apnar order {order_id}: {status}. Tai policy onujayi ekhon ar ei poriborton kora jabe na. Kichui bodlano hoyni. Help lagle team member er shathe kotha bolte chan likhun."),
    "confirm_change": (
        "I want to be sure before I change anything, so this message has not changed order {order_id}. If you want to cancel or return it, please write that with the order number.",
        "কিছু পরিবর্তনের আগে নিশ্চিত হতে চাই। এই মেসেজের কারণে অর্ডার {order_id}-এ কিছু বদলানো হয়নি। বাতিল বা ফেরত দিতে চাইলে অর্ডার নম্বরসহ লিখুন।",
        "Kichu bodlanor age nishchit hote chai. Ei message er karone order {order_id} e kichu bodlano hoyni. Cancel ba return korte chaile order number shoho likhun."),
    "need_address": (
        "Please send the full new address for order {order_id}. Nothing has been changed yet.",
        "অর্ডার {order_id}-এর জন্য সম্পূর্ণ নতুন ঠিকানাটি লিখে পাঠান। এখনো কিছু পরিবর্তন করা হয়নি।",
        "Order {order_id} er jonno puro notun address ta likhe pathan. Ekhono kichu bodlano hoyni."),
    "address_changed": (
        "The delivery address for order {order_id} is now: {address}.",
        "অর্ডার {order_id}-এর নতুন ডেলিভারি ঠিকানা: {address}।",
        "Order {order_id} er notun delivery address: {address}."),
    "superseded": (
        "There is a newer message from you, so I have not made this change to order {order_id}. If you still want it, please send it again.",
        "আপনার আরও নতুন একটি মেসেজ আছে, তাই অর্ডার {order_id}-এ এই পরিবর্তনটি করিনি। এখনো চাইলে আবার লিখুন।",
        "Apnar aro notun ekta message ache, tai order {order_id} e ei poriborton ta korini. Ekhono chaile abar likhun."),
    "refund_not_paid": (
        "Order {order_id} is cash on delivery and has not been delivered, so there is no payment to refund.",
        "অর্ডার {order_id} ক্যাশ অন ডেলিভারি এবং এখনো ডেলিভারি হয়নি, তাই ফেরত দেওয়ার মতো কোনো পেমেন্ট নেই।",
        "Order {order_id} cash on delivery ar deliver hoyni, tai refund korar moto kono payment nei."),
    "refund_reason": (
        "I can help with order {order_id}. Why would you like to return it? For example: it is damaged, or you changed your mind.",
        "অর্ডার {order_id} নিয়ে সাহায্য করছি। কেন ফেরত দিতে চান? যেমন: পণ্যটি নষ্ট, অথবা মত বদলেছেন।",
        "Order {order_id} niye help korchi. Keno ferot dite chan? Jemon: item ta nosto, ba mot bodlechen."),
    "refund_condition": (
        "Please confirm that the item in order {order_id} is {condition}. Then I can continue with the refund.",
        "অর্ডার {order_id}-এর পণ্যটি {condition} কি না নিশ্চিত করুন। এরপর রিফান্ডের কাজ এগোবে।",
        "Order {order_id} er item ta {condition} kina confirm korun. Tarpor refund er kaj egobe."),
    "refund_not_returnable": (
        "Our policy does not allow returns for this item, so I cannot refund order {order_id}. If it arrived damaged or expired, please tell me.",
        "আমাদের নীতিমালায় এই পণ্য ফেরত নেওয়া হয় না, তাই অর্ডার {order_id} রিফান্ড করা যাচ্ছে না। পণ্যটি নষ্ট বা মেয়াদোত্তীর্ণ হলে জানান।",
        "Amader policy te ei item ferot neya hoy na, tai order {order_id} refund kora jacche na. Item nosto ba expired hole janan."),
    "refund_auto": (
        "Your refund of {amount} for order {order_id} is approved and is being sent. We will message you when it is complete.",
        "অর্ডার {order_id}-এর {amount} রিফান্ড অনুমোদিত হয়েছে এবং পাঠানো হচ্ছে। সম্পন্ন হলে আপনাকে জানানো হবে।",
        "Order {order_id} er {amount} refund approve hoyeche ar pathano hocche. Shesh hole apnake janano hobe."),
    "refund_pending": (
        "I have sent your refund request for order {order_id} ({amount}) to a team member for approval. No money has moved yet. We will message you with the decision.",
        "অর্ডার {order_id}-এর রিফান্ডের অনুরোধ ({amount}) অনুমোদনের জন্য আমাদের একজন সহকর্মীর কাছে পাঠিয়েছি। এখনো কোনো টাকা পাঠানো হয়নি। সিদ্ধান্ত হলে আপনাকে জানানো হবে।",
        "Order {order_id} er refund request ({amount}) approval er jonno ekjon team member er kache pathiyechi. Ekhono kono taka pathano hoyni. Decision hole apnake janano hobe."),
    "photo": (
        "Please keep a clear photo of the damage ready; the team member will ask for it.",
        "নষ্ট অংশের একটি পরিষ্কার ছবি তুলে রাখুন; আমাদের সহকর্মী সেটি চাইবেন।",
        "Nosto jaygar ekta clear photo tule rakhun; team member sheta chaiben."),
    "refund_exists_pending_approval": (
        "Your refund request for order {order_id} is already waiting for approval by a team member. You do not need to ask again; we will message you with the decision.",
        "অর্ডার {order_id}-এর রিফান্ডের অনুরোধ আগে থেকেই অনুমোদনের অপেক্ষায় আছে। আবার লেখার দরকার নেই; সিদ্ধান্ত হলে জানানো হবে।",
        "Order {order_id} er refund request agei approval er opekkhay ache. Abar lekhar dorkar nei; decision hole janano hobe."),
    "refund_exists_approved": (
        "The refund for order {order_id} is approved and is being processed. We will message you when it is complete.",
        "অর্ডার {order_id}-এর রিফান্ড অনুমোদিত হয়েছে এবং প্রক্রিয়া চলছে। সম্পন্ন হলে জানানো হবে।",
        "Order {order_id} er refund approve hoyeche ar process hocche. Shesh hole janano hobe."),
    "refund_exists_needs_attention": (
        "The refund for order {order_id} is approved but the payment is delayed. A team member is checking it and will contact you.",
        "অর্ডার {order_id}-এর রিফান্ড অনুমোদিত, কিন্তু পেমেন্টে দেরি হচ্ছে। আমাদের একজন সহকর্মী দেখছেন এবং যোগাযোগ করবেন।",
        "Order {order_id} er refund approve hoyeche, kintu payment e deri hocche. Ekjon team member dekhchen ar jogajog korben."),
    "refund_exists_succeeded": (
        "The refund of {amount} for order {order_id} has already been sent.",
        "অর্ডার {order_id}-এর {amount} রিফান্ড আগেই পাঠানো হয়েছে।",
        "Order {order_id} er {amount} refund agei pathano hoyeche."),
    "refund_exists_rejected": (
        "A team member has already reviewed the refund for order {order_id} and did not approve it. I have asked them to contact you.",
        "অর্ডার {order_id}-এর রিফান্ড আমাদের একজন সহকর্মী দেখেছেন এবং অনুমোদন করেননি। আপনার সঙ্গে যোগাযোগ করতে বলেছি।",
        "Order {order_id} er refund ekjon team member dekhechen, approve koren ni. Apnar shathe jogajog korte bolechi."),
    "handover": (
        "I have passed this to a team member, who will contact you on this number. Nothing has been changed or refunded in the meantime.",
        "বিষয়টি আমাদের একজন সহকর্মীর কাছে পাঠিয়েছি, তিনি এই নম্বরে যোগাযোগ করবেন। এর মধ্যে কোনো পরিবর্তন বা রিফান্ড করা হয়নি।",
        "Bishoy ta ekjon team member er kache pathiyechi, tini ei number e jogajog korben. Er moddhe kono poriborton ba refund kora hoyni."),
    # For orders where something has already happened, so "nothing has been changed" would be false or soon become false.
    "follow_up": (
        "I have passed this to a team member, who will contact you on this number.",
        "বিষয়টি আমাদের একজন সহকর্মীর কাছে পাঠিয়েছি, তিনি এই নম্বরে যোগাযোগ করবেন।",
        "Bishoy ta ekjon team member er kache pathiyechi, tini ei number e jogajog korben."),
    "withdraw_pending": (
        "I have added your message to the refund request for order {order_id}. A team member will read it before deciding. No money has moved yet.",
        "অর্ডার {order_id}-এর রিফান্ডের অনুরোধের সঙ্গে আপনার মেসেজটি যোগ করেছি। সিদ্ধান্তের আগে আমাদের একজন সহকর্মী এটি পড়বেন। এখনো কোনো টাকা পাঠানো হয়নি।",
        "Order {order_id} er refund request er shathe apnar message ta jog korechi. Decision er age ekjon team member eta porben. Ekhono kono taka pathano hoyni."),
    "withdraw_approved": (
        "The refund for order {order_id} is already approved and may already have been sent, so I cannot stop it here.",
        "অর্ডার {order_id}-এর রিফান্ড আগেই অনুমোদিত হয়েছে এবং টাকা হয়তো পাঠানো হয়ে গেছে, তাই আমি এখান থেকে থামাতে পারছি না।",
        "Order {order_id} er refund agei approve hoyeche, taka hoyto pathano hoye geche, tai ami ekhan theke thamate parchi na."),
    "withdraw_rejected": (
        "The refund request for order {order_id} is already closed. No refund will be sent.",
        "অর্ডার {order_id}-এর রিফান্ডের অনুরোধ আগেই বন্ধ হয়েছে। কোনো রিফান্ড পাঠানো হবে না।",
        "Order {order_id} er refund request agei bondho hoyeche. Kono refund pathano hobe na."),
    "withdraw_cancelled": (
        "Your order {order_id} is already cancelled, and I cannot reopen it myself.",
        "আপনার অর্ডার {order_id} আগেই বাতিল হয়েছে, আমি নিজে সেটি আবার চালু করতে পারি না।",
        "Apnar order {order_id} agei cancel hoyeche, ami nije sheta abar chalu korte pari na."),
    "withdraw_nothing": (
        "Order {order_id} ({item}) is {status}. There is no cancellation or refund request on it.",
        "অর্ডার {order_id} ({item}): {status}। এতে কোনো বাতিল বা রিফান্ডের অনুরোধ নেই।",
        "Order {order_id} ({item}): {status}. Ete kono cancel ba refund request nei."),
    "policy_text": (
        "Here is our current policy:\n{policy}\nA team member will follow up on your question.",
        "আমাদের বর্তমান নীতিমালা:\n{policy}\nআপনার প্রশ্নের উত্তর দিতে আমাদের একজন সহকর্মী যোগাযোগ করবেন।",
        "Amader ekhonkar policy:\n{policy}\nApnar proshner uttor dite ekjon team member jogajog korben."),
    "help": (
        "I can help with order status, cancellations, address changes, refunds and our policies, or pass you to a team member. What do you need?",
        "আমি অর্ডারের অবস্থা, বাতিল, ঠিকানা পরিবর্তন, রিফান্ড ও নীতিমালা নিয়ে সাহায্য করতে পারি, অথবা আমাদের টিমের কাছে পাঠাতে পারি। কী দরকার জানান।",
        "Ami order status, cancel, address change, refund ar policy niye help korte pari, ba team member er kache pathate pari. Ki dorkar janan."),
    "refund_done": (
        "Your refund of {amount} for order {order_id} has been sent.",
        "অর্ডার {order_id}-এর {amount} রিফান্ড পাঠানো হয়েছে।",
        "Order {order_id} er {amount} refund pathano hoyeche."),
    "refund_closed": (
        "The refund request for order {order_id} is closed and no refund will be sent. Reply here if you still need help.",
        "অর্ডার {order_id}-এর রিফান্ডের অনুরোধ বন্ধ করা হয়েছে, কোনো রিফান্ড পাঠানো হবে না। আরও সাহায্য লাগলে এখানে লিখুন।",
        "Order {order_id} er refund request bondho kora hoyeche, kono refund pathano hobe na. Aro help lagle ekhane likhun."),
    "refund_rejected": (
        "A team member reviewed your refund request for order {order_id} and could not approve it. Reply here if you want to talk to them.",
        "অর্ডার {order_id}-এর রিফান্ডের অনুরোধটি আমাদের একজন সহকর্মী দেখেছেন এবং অনুমোদন করতে পারেননি। কথা বলতে চাইলে এখানে লিখুন।",
        "Order {order_id} er refund request ekjon team member dekhechen, approve korte paren ni. Kotha bolte chaile ekhane likhun."),
}


def render(key: str, lang: str, **params) -> str:
    return T[key][LANGS.index(lang)].format(**params)


def status_word(status: str, lang: str) -> str:
    return STATUS[status][LANGS.index(lang)]


def money(amount: int, lang: str) -> str:
    return {"en": f"BDT {amount:,}", "bn": f"{amount:,} টাকা", "banglish": f"{amount:,} taka"}[lang]
