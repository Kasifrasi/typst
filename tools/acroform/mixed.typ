#set page(width: 14cm, height: auto, margin: 15mm)
#set text(font: "DejaVu Sans Mono")
#set par(spacing: 10pt)
#form[
  = Delivery fee
  Change the quantity from 1 to 3 and leave the field.
  The delivery fee should change from 2 to 5 and the total from 12 to 35.

  #form.label(<qty>)[Quantity]
  #form.textbox(name: "qty", value: "1", pdf-auto-size: true) <qty>

  #form.label(<sum>)[Total]
  #form.textbox(
    name: "sum", value: "12", disabled: true, pdf-calculation-order: 3,
    pdf-calculate: "event.value = Number(this.getField('base').value) + Number(this.getField('fee').value);",
  ) <sum>

  #form.label(<fee>)[Delivery fee]
  #form.choice(
    name: "fee", value: "2", options: ("2", "5"), pdf-editable: true,
    pdf-auto-size: true, pdf-calculation-order: 2,
    pdf-calculate: "event.value = Number(this.getField('base').value) > 20 ? '5' : '2';",
  ) <fee>

  #form.label(<base>)[Subtotal]
  #form.textbox(
    name: "base", value: "10", disabled: true, pdf-calculation-order: 1,
    pdf-calculate: "event.value = Number(this.getField('qty').value) * 10;",
  ) <base>
]
