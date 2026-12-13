#set page(width: 14cm, height: auto, margin: 15mm)
#set par(spacing: 10pt)
#form[
  = Calculation order
  Enter 3 and leave the quantity field. With scripting enabled, the subtotal
  becomes 6 and the formatted total becomes \[7\].

  #form.label(<qty>)[Quantity]
  #form.textbox(
    name: "qty", value: "2",
    pdf-keystroke: "event.rc = event.willCommit || /^[0-9]*$/.test(event.change);",
    pdf-validate: "event.rc = /^[0-9]+$/.test(event.value);",
  ) <qty>

  #form.label(<total>)[Total]
  #form.textbox(
    name: "total", value: "5", disabled: true,
    pdf-calculate: "event.value = Number(this.getField('subtotal').value) + 1;",
    pdf-calculation-order: 2,
    pdf-initial-display: "[5]",
    pdf-format: "event.value = '[' + event.value + ']';",
  ) <total>

  #form.label(<sub>)[Subtotal]
  #form.textbox(
    name: "subtotal", value: "4", disabled: true,
    pdf-calculate: "event.value = Number(this.getField('qty').value) * 2;",
    pdf-calculation-order: 1,
  ) <sub>

  == Shared currency
  Choose USD in either dropdown. Both should show USD after reopening.

  #let currency = form.choice.with(
    name: "unit", options: ("EUR", "USD", "MZN"), value: "EUR",
    pdf-editable: true, pdf-shared: true,
  )
  #grid(
    columns: (1fr, 1fr), gutter: 10pt,
    [#form.label(<unit>)[Order]],
    [#form.label(<receipt>)[Receipt]],
    [#currency(width: 100%) <unit>],
    [#currency(width: 70%) <receipt>],
  )
]
