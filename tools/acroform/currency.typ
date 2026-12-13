#set page(width: 14cm, height: auto, margin: 15mm)
#set par(spacing: 10pt)
#let currency = form.choice.with(
  name: "currency",
  options: ("EUR", "USD"),
  value: "MZN",
  pdf-editable: true,
  pdf-shared: true,
)
#form[
  = Shared currency
  The initial value MZN is outside the list. Some readers show a blank
  control here. Choose USD, save, and reopen to check both placements.
  Reset should restore MZN in readers that support free text.

  #form.label(<request>)[Request]
  #currency() <request>

  #form.label(<balance>)[Balance]
  #currency() <balance>

  #form.button(action: "reset")[Reset]
]
