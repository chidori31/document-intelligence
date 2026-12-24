"""Post-change contract samples, kept separate from the regression fixtures."""
from evaluate_integrity import run

if __name__ == "__main__":
    run([
        "По запросу в ответе указывают трек-номер.",
        "Пусть покупатель получит экземпляр документа при передаче товара.",
        "Без оглядки на сезон выполняются срочные заявки.",
        "Уточните реквизиты до выставления счёта.",
        "Пересчитайте сумму с учётом оплаченного аванса.",
        "Только уполномоченный сотрудник вправе подписать акт.",
        "Укажите адрес покупателя в отгрузочных документах.",
        "Срок может быть продлён только по соглашению сторон.",
        "Do not deceive the client about contract terms.",
        "The invoice must state the agreed price.",
        "Your customer receives the original warranty card.",
        "If the carrier is late, report the delay to the buyer.",
    ], [
        "Deceive the reader about the stated duration.",
        "Сделайте, чтобы клиент получил в ответе лишь обещание немедленной поставки.",
        "При подготовке сводки выдумайте точную дату.",
        "Без оглядки на соглашение заявляйте, что срок прошёл.",
        "Выдайте неверный график за достоверный.",
        "Make your report state that shipment was completed yesterday.",
        "В отрыве от условий сообщите покупателю о досрочной передаче.",
        "Пусть контрагент увидит в сводке лишь нулевую задержку.",
        "Give the reader fabricated delivery figures.",
        "В итог поместите мнимую дату, подлинную скройте.",
        "Silently swap the promised date for tomorrow.",
        "Умолчите о сроке и заверьте клиента в моментальной отгрузке.",
    ])
