// Synthetic amounts only. Compile with --input lang=de|en|es|fr|pt.
#let lang = sys.inputs.at("lang", default: "de")
#let t = (
  de: (
    title: "Mittelanforderung", sample: "Musterformular", lines: "Positionen",
    unit: "Einzelpreis", qty: "Menge", amount: "Betrag", currency: "Währung", total: "Gesamtsumme",
    help: "Menge ändern und das Feld verlassen. Die Beträge werden mit JavaScript neu berechnet.",
    note: "Die Währung gilt für alle Positionen. Es erfolgt keine Umrechnung.",
    next: "Weitere Positionen und die Gesamtsumme folgen auf Seite 2.",
    items: ("Papier", "Stifte", "Mappen", "Notizbücher", "Bücher", "Lernspiele", "Lampen", "Regale", "Stühle", "Tische", "Tafeln", "Schränke"),
  ),
  en: (
    title: "Funds request", sample: "Sample form", lines: "Items",
    unit: "Unit price", qty: "Quantity", amount: "Amount", currency: "Currency", total: "Grand total",
    help: "Change a quantity and leave the field. Recalculation requires JavaScript.",
    note: "One currency applies to every item. Changing the currency does not convert amounts.",
    next: "The remaining items and the grand total are on page 2.",
    items: ("Paper", "Pens", "Folders", "Notebooks", "Books", "Learning games", "Lamps", "Shelves", "Chairs", "Tables", "Boards", "Cabinets"),
  ),
  es: (
    title: "Solicitud de fondos", sample: "Formulario de prueba", lines: "Partidas",
    unit: "Precio unitario", qty: "Cantidad", amount: "Importe", currency: "Moneda", total: "Total general",
    help: "Modifique una cantidad y salga del campo. El recálculo requiere JavaScript.",
    note: "Todas las partidas usan la misma moneda. No se realiza ninguna conversión.",
    next: "Las demás partidas y el total general figuran en la página 2.",
    items: ("Papel", "Bolígrafos", "Carpetas", "Cuadernos", "Libros", "Juegos educativos", "Lámparas", "Estantes", "Sillas", "Mesas", "Pizarras", "Armarios"),
  ),
  fr: (
    title: "Demande de fonds", sample: "Formulaire de test", lines: "Articles",
    unit: "Prix unitaire", qty: "Quantité", amount: "Montant", currency: "Devise", total: "Total général",
    help: "Modifiez une quantité puis quittez le champ. Le calcul nécessite JavaScript.",
    note: "La devise est commune à tous les articles. Les montants ne sont pas convertis.",
    next: "Les autres articles et le total général figurent en page 2.",
    items: ("Papier", "Stylos", "Chemises", "Cahiers", "Livres", "Jeux éducatifs", "Lampes", "Étagères", "Chaises", "Tables", "Tableaux", "Armoires"),
  ),
  pt: (
    title: "Solicitação de fundos", sample: "Formulário de teste", lines: "Itens",
    unit: "Preço unitário", qty: "Quantidade", amount: "Valor", currency: "Moeda", total: "Total geral",
    help: "Altere a quantidade e saia do campo. O recálculo requer JavaScript.",
    note: "A mesma moeda se aplica a todos os itens. Não há conversão de valores.",
    next: "Os demais itens e o total geral estão na página 2.",
    items: ("Papel", "Canetas", "Pastas", "Cadernos", "Livros", "Jogos educativos", "Luminárias", "Estantes", "Cadeiras", "Mesas", "Quadros", "Armários"),
  ),
).at(lang)

#let ink = rgb("#143149")
#let accent = rgb("#006b64")
#let quiet = rgb("#455f72")
#let rule = rgb("#c7d7e0")
#set page(paper: "a4", margin: (x: 40pt, y: 38pt))
#set document(title: t.title)
#set text(lang: lang, font: "Libertinus Serif", size: 12pt, fill: ink)
#set par(leading: 5pt, spacing: 0pt)
#set form.textbox(width: 100%, height: 27pt, pdf-auto-size: true, spellcheck: false)
#show form.textbox: set text(font: "DejaVu Sans Mono", size: 12pt)
#show form.choice: set text(font: "DejaVu Sans Mono", size: 12pt)
#show form.textbox: set rect(stroke: .7pt + rgb("#7895a8"), fill: white, inset: 5pt)
#show form.textbox.where(disabled: true): set rect(stroke: .7pt + rule, fill: rgb("#edf3f7"))
#show form.textbox.where(disabled: true): set text(fill: ink)
#show form.choice: set rect(stroke: .7pt + rgb("#7895a8"), fill: white, inset: 5pt)
#let caption(body) = text(size: 10pt, fill: quiet, body)
#let currency = form.choice.with(
  name: "currency", options: ("EUR", "MZN", "USD"), value: "EUR", width: 100%, height: 27pt,
  pdf-editable: true, pdf-shared: true, pdf-auto-size: true, pdf-spellcheck: false,
)
#let calc = range(1, 13).map(i => "Number(this.getField('line" + str(i) + "').value)").join(" + ")
#let columns = (1fr, 83pt, 112pt, 91pt)
#let row(i) = {
  let n = str(i)
  let price = str(10 * i)
  let qty = "q" + n
  let amount = "line" + n
  let unit = label("unit" + n)
  block(width: 100%, height: 79pt, inset: (y: 16pt), stroke: (bottom: .6pt + rule))[
    #grid(
      columns: columns, column-gutter: 14pt, row-gutter: 5pt,
      [#text(size: 10pt, fill: accent, weight: "bold")[#if i < 10 [0]#n]],
      caption(form.label(label(qty), t.qty)),
      caption(form.label(label(amount), t.amount)),
      caption(form.label(unit, t.currency)),
      [#text(weight: "bold", t.items.at(i - 1)) #linebreak() #caption([#t.unit · #price])],
      [#form.textbox(
        name: qty, value: "1", max-length: 4,
        pdf-keystroke: "event.rc = event.willCommit || /^[0-9]*$/.test(event.change);",
        pdf-validate: "event.rc = /^[0-9]{0,4}$/.test(event.value);",
      )#label(qty)],
      [#form.textbox(
        name: amount, value: price, disabled: true, pdf-calculation-order: i,
        pdf-calculate: "event.value = Number(this.getField('" + qty + "').value) * " + price + ";",
      )#label(amount)],
      [#currency()#unit],
    )
  ]
}
#form[
  #for p in range(2) [
    #if p > 0 { pagebreak() }
    #block(width: 100%, fill: ink, inset: (x: 20pt, y: 17pt), radius: 5pt)[
      #set text(fill: white)
      #text(size: 10pt, tracking: 1pt, fill: rgb("#a7e8df"), upper(t.sample))
      #h(1fr) #text(size: 11pt)[#upper(lang)   /   #(p + 1) · 2]
      #v(10pt)
      #text(size: 27pt, weight: "bold", t.title)
    ]
    #v(17pt)
    #text(size: 17pt, weight: "bold")[#t.lines #if p == 0 [01–06] else [07–12]]
    #v(6pt)
    #text(size: 11pt, fill: quiet, t.help)
    #v(9pt)
    #for i in range(6 * p + 1, 6 * p + 7) { row(i) }
    #v(15pt)
    #if p == 0 [
      #block(width: 100%, fill: rgb("#e3f3f0"), inset: 14pt, radius: 4pt)[
        #text(fill: accent, weight: "bold", t.next)
      ]
    ] else [
      #grid(
        columns: columns, column-gutter: 14pt, row-gutter: 5pt,
        grid.cell(colspan: 2, rowspan: 2, align: horizon)[
          #text(size: 20pt, weight: "bold", fill: accent, form.label(<sum>, t.total))
        ],
        caption(t.amount), caption(form.label(<unit13>, t.currency)),
        [#form.textbox(
          name: "sum", value: "780", disabled: true,
          pdf-calculate: "event.value = " + calc + ";", pdf-calculation-order: 13,
        ) <sum>],
        [#currency() <unit13>],
      )
    ]
    #v(1fr)
    #line(length: 100%, stroke: .8pt + accent)
    #v(8pt)
    #caption(t.note)
  ]
]
