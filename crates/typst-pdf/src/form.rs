use std::collections::HashMap;

use az::SaturatingAs;
use ecow::EcoString;
use indexmap::IndexMap;
use krilla::action::{
    Action, ActionFieldFilter, JavaScriptAction, ResetFormAction, SubmissionFormat,
    SubmitFormAction,
};
use krilla::annotation as ka;
use krilla::configure::{Accessibility, PdfVersion};
use krilla::form as kf;
use krilla::form::variable_text::{FormFont, TextAlignment, VariableAppearance};
use krilla::geom as kg;
use krilla::num::NormalizedF32;
use krilla::page::Page;
use krilla::stream::Stream;
use krilla::surface::Surface;
use krilla::tagging::Identifier;
use krilla::text::StandardFont;
use rustc_hash::FxBuildHasher;
use typst_layout::PagedDocument;
use typst_library::diag::{
    At, ExpectInternal, SourceResult, bail, panic_internal, warning,
};
use typst_library::foundations::{
    Content, IntoValue, NativeElement, Repr, Smart, StyleChain,
};
use typst_library::introspection::{Introspector, Location};
use typst_library::layout::{Abs, FixedAlignment, Frame, FrameItem, Sides, Transform};
use typst_library::model::{
    ContentType, FieldAppearanceKind, FieldWidget, FontType, FormButton, FormCheckbox,
    FormChoice, FormElem, FormLabel, FormRadioGroup, FormSignature, FormTextbox,
    HttpMethod, TextboxKind, VariableText, WidgetAction, form_fields_selector,
    gen_field_name,
};
use typst_library::visualize::Paint;
use typst_syntax::Span;

use crate::convert::{FrameContext, GlobalContext, PageIndexConverter, handle_frame};
use crate::tags::{self, AnnotationId};
use crate::util::{RectExt, bounding_box};

/// An interactive form field in a PDF document.
#[derive(Debug)]
pub(crate) struct Field {
    /// The full name of the field (i.e., possibly including periods `.`).
    name: EcoString,
    /// The span of the element defining this field.
    span: Span,
    /// The underlying krilla field.
    krilla_field: kf::FieldKind,
    calculation_order: Option<u32>,
    auto_size: bool,
    has_editing_style: bool,
}

impl Field {
    pub(crate) fn new(
        document: &PagedDocument,
        pages: &PageIndexConverter,
        field: Content,
        name_generator: impl FnOnce() -> EcoString,
    ) -> SourceResult<Self> {
        let styles = StyleChain::default();
        let span = field.span();

        let get_alt_name = || {
            field
                .label()
                .map(|label| {
                    let all_labels =
                        document.introspector().query(&FormLabel::ELEM.where_(
                            [(FormLabel::target.index(), label.into_value())].into(),
                        ));
                    match all_labels.as_slice() {
                        [first, second, ..] => bail!(
                            span, "form field has more than one label";
                            hint: "only one label is allowed in this export format";
                            hint[first.span()]: "one label is here";
                            hint[second.span()]: "another label is here";
                        ),
                        [label] => Ok(Some(label.plain_text())
                            .filter(|s| !s.trim().is_empty())
                            .map(Into::into)),
                        [] => Ok(None),
                    }
                })
                .transpose()
                .map(Option::flatten)
        };

        let script = |source: &Option<EcoString>| {
            source
                .as_ref()
                .map(|source| {
                    JavaScriptAction::new(source.to_string())
                        .map_err(|err| err.to_string())
                        .at(span)
                })
                .transpose()
        };
        let order =
            |has_calculation: bool, order: Option<u32>| -> SourceResult<Option<u32>> {
                match (has_calculation, order) {
                    (true, order) => Ok(Some(order.unwrap_or_default())),
                    (false, None) => Ok(None),
                    (false, Some(_)) => {
                        bail!(span, "pdf-calculation-order requires pdf-calculate")
                    }
                }
            };
        let mut auto_size = false;
        let mut calculation_order = None;
        let (name, krilla_field) = if let Some(button) = field.to_packed::<FormButton>() {
            let name = button.name.get_cloned(styles).unwrap_or_else(name_generator);
            let partial_name = name.rsplit('.').next().unwrap().to_string();

            let alt_name = Some(button.body.plain_text().to_string())
                .filter(|s| !s.trim().is_empty())
                .map(SourceResult::Ok)
                .transpose()
                .or_else(|_| get_alt_name())?;
            let disabled = button.disabled.get(styles);

            let krilla_field = kf::FormField::push_button(partial_name)
                .with_location(Some(span.into_raw()))
                .with_alt_name(alt_name)
                .with_read_only(disabled);

            (name, krilla_field.into())
        } else if let Some(checkbox) = field.to_packed::<FormCheckbox>() {
            let name = checkbox.name.get_cloned(styles).unwrap_or_else(name_generator);
            let partial_name = name.rsplit('.').next().unwrap().to_string();

            let checked = checkbox.checked.get(styles);
            let required = checkbox.required.get(styles);
            let read_only = checkbox.disabled.get(styles);

            let krilla_field = kf::FormField::checkbox(partial_name, checked)
                .with_location(Some(span.into_raw()))
                .with_alt_name(get_alt_name()?)
                .with_default_checked(Some(checked))
                .with_required(required)
                .with_read_only(read_only);

            (name, krilla_field.into())
        } else if let Some(radio_group) = field.to_packed::<FormRadioGroup>() {
            let name = radio_group.name.get_cloned(styles).unwrap_or_else(name_generator);
            let partial_name = name.rsplit('.').next().unwrap().to_string();

            let introspector = document.introspector();
            let selected = radio_group
                .resolve_selected_late(introspector.as_ref())?
                // A page selection can omit the checked button while leaving
                // siblings in the PDF. Neither /V nor /DV may name a missing state.
                .filter(|button| {
                    introspector
                        .page(button.location().unwrap())
                        .is_none_or(|page| pages.pdf_page_index(page.get() - 1).is_some())
                })
                .map(|button| {
                    button
                        .resolved_value
                        .as_ref()
                        .map(|s| s.to_string())
                        .expect_internal("radio button's resolved value is unset")
                        .at(span)
                })
                .transpose()?;
            let required = radio_group.required.get(styles);
            let read_only = radio_group.disabled.get(styles);

            let krilla_field = kf::FormField::radio(partial_name, selected.clone())
                .with_location(Some(span.into_raw()))
                .with_alt_name(
                    radio_group
                        .title
                        .get_ref(styles)
                        .as_ref()
                        .map(|elem| elem.plain_text().to_string()),
                )
                .with_default_value(selected)
                .with_required(required)
                .with_read_only(read_only);

            (name, krilla_field.into())
        } else if let Some(textbox) = field.to_packed::<FormTextbox>() {
            let name = textbox.name.get_cloned(styles).unwrap_or_else(name_generator);
            let partial_name = name.rsplit('.').next().unwrap().to_string();

            let kind = textbox.kind.get(styles);
            let value = textbox.value.get_ref(styles).as_ref().map(Into::into);
            let multiline = kind == TextboxKind::MultiLine;
            let required = textbox.required.get(styles);
            let read_only = textbox.disabled.get(styles);
            let max_length =
                textbox.max_length.get(styles).map(|i| i.saturating_as::<i32>());
            let fixed_width = kind == TextboxKind::FixedWidth;
            let spellcheck = textbox.spellcheck.get(styles).unwrap_or(true);

            auto_size = textbox.pdf_auto_size.get(styles);
            let calculate = script(textbox.pdf_calculate.get_ref(styles))?;
            calculation_order =
                order(calculate.is_some(), textbox.pdf_calculation_order.get(styles))?;

            let krilla_field = kf::FormField::text(partial_name)
                .with_action_keystroke(script(textbox.pdf_keystroke.get_ref(styles))?)
                .with_action_validate(script(textbox.pdf_validate.get_ref(styles))?)
                .with_action_format(script(textbox.pdf_format.get_ref(styles))?)
                .with_action_calculate(calculate)
                .with_location(Some(span.into_raw()))
                .with_alt_name(get_alt_name()?)
                .with_value(value.clone())
                .with_default_value(value)
                .with_multiline(multiline)
                .with_scrollable(textbox.pdf_scrollable.get(styles))
                .with_required(required)
                .with_read_only(read_only)
                .with_max_length(max_length)
                .with_comb(fixed_width)
                .with_spellcheck(spellcheck);

            (name, krilla_field.into())
        } else if let Some(choice_field) = field.to_packed::<FormChoice>() {
            let name =
                choice_field.name.get_cloned(styles).unwrap_or_else(name_generator);
            let partial_name = name.rsplit('.').next().unwrap().to_string();

            let multiple = choice_field.multiple.get(styles);
            let editable = choice_field.pdf_editable.get(styles);
            if multiple && editable {
                bail!(span, "pdf-editable requires a dropdown");
            }
            let spellcheck = choice_field.pdf_spellcheck.get(styles);
            if !spellcheck && !editable {
                bail!(span, "disabling pdf-spellcheck requires an editable dropdown");
            }
            auto_size = choice_field.pdf_auto_size.get(styles);
            let keystroke = script(choice_field.pdf_keystroke.get_ref(styles))?;
            let validate = script(choice_field.pdf_validate.get_ref(styles))?;
            let format = script(choice_field.pdf_format.get_ref(styles))?;
            let calculate = script(choice_field.pdf_calculate.get_ref(styles))?;
            calculation_order = order(
                calculate.is_some(),
                choice_field.pdf_calculation_order.get(styles),
            )?;
            let value = choice_field
                .value_indices
                .as_ref()
                .expect_internal("synthesized `value_indices` not set")
                .at(span)?;
            let required = choice_field.required.get(styles);
            let read_only = choice_field.disabled.get(styles);

            let options = choice_field.options.get_ref(styles);
            let options = options
                .0
                .iter()
                .map(|option| {
                    kf::kind::ChoiceOption::new(
                        option.mapping_name.to_string(),
                        option.display_name.as_ref().map(|s| s.to_string()).custom(),
                    )
                })
                .collect();

            let sorter = choice_field.pdf_sorter(styles)?;
            let krilla_field = if multiple {
                let mut krilla_field = kf::FormField::listbox(partial_name)
                    .with_action_keystroke(keystroke)
                    .with_action_validate(validate)
                    .with_action_format(format)
                    .with_action_calculate(calculate)
                    .with_location(Some(span.into_raw()))
                    .with_alt_name(get_alt_name()?)
                    .with_value(value.to_vec())
                    .with_default_value(value.to_vec())
                    .with_options(options)
                    .with_multiple_options(true)
                    .with_required(required)
                    .with_read_only(read_only);
                if let Some(compare) = sorter {
                    krilla_field.set_sort_by(compare);
                }
                krilla_field.into()
            } else {
                let value = value.first().copied();
                let mut krilla_field = kf::FormField::combobox(partial_name)
                    .with_action_keystroke(keystroke)
                    .with_action_validate(validate)
                    .with_action_format(format)
                    .with_action_calculate(calculate)
                    .with_edit(editable)
                    .with_spellcheck(spellcheck)
                    .with_location(Some(span.into_raw()))
                    .with_alt_name(get_alt_name()?)
                    .with_value(value)
                    .with_default_value(value)
                    .with_options(options)
                    .with_required(required)
                    .with_read_only(read_only);
                if let Some(compare) = sorter {
                    krilla_field.set_sort_by(compare);
                }
                if editable
                    && value.is_none()
                    && let Some(custom) = choice_field.value.get_ref(styles).0.first()
                {
                    krilla_field.set_custom_value(Some(custom.to_string()));
                    krilla_field.set_custom_default_value(Some(custom.to_string()));
                }
                krilla_field.into()
            };

            (name, krilla_field)
        } else if let Some(signature_field) = field.to_packed::<FormSignature>() {
            let name =
                signature_field.name.get_cloned(styles).unwrap_or_else(name_generator);
            let partial_name = name.rsplit('.').next().unwrap().to_string();

            let krilla_field = kf::FormField::signature(partial_name)
                .with_location(Some(span.into_raw()))
                .with_alt_name(get_alt_name()?);

            (name, krilla_field.into())
        } else {
            panic_internal("unknown field type").at(field.span())?
        };

        if name.split('.').any(str::is_empty) {
            bail!(
                span, "PDF form field name `{}` has an empty component", name.repr();
                hint: "use non-empty names between periods and at both ends";
            );
        }

        Ok(Self {
            name,
            span,
            krilla_field,
            calculation_order,
            auto_size,
            has_editing_style: false,
        })
    }

    fn set_editing_style(&mut self, ap: VariableAppearance, alignment: TextAlignment) {
        match &mut self.krilla_field {
            kf::FieldKind::Text(field) => {
                field.set_appearance(ap);
                field.set_text_alignment(alignment);
            }
            kf::FieldKind::ListBox(field) => {
                field.set_appearance(ap);
                field.set_text_alignment(alignment);
            }
            kf::FieldKind::ComboBox(field) => {
                field.set_appearance(ap);
                field.set_text_alignment(alignment);
            }
            _ => return,
        }
        self.has_editing_style = true;
    }

    fn insert_annotation(
        &mut self,
        page: &mut Page,
        annotation: WidgetAnnotation,
        action: Option<Action>,
        editing_appearance: Option<VariableAppearance>,
    ) -> SourceResult<Identifier> {
        let span = annotation.span;
        if let (Some(ap), Some(alignment)) =
            (editing_appearance, annotation.get_krilla_text_alignment())
        {
            self.set_editing_style(ap, alignment);
        }
        let describe = annotation.describe;
        let identifier = match &mut self.krilla_field {
            kf::FieldKind::PushButton(form_field) => {
                let body = annotation
                    .appearance
                    .single()
                    .expect_internal("push button does not have single appearance")
                    .at(span)?;
                let widget = form_field
                    .new_widget(annotation.bbox, body.normal)
                    .with_rollover_appearance(body.hover)
                    .with_down_appearance(body.down);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
            kf::FieldKind::Checkbox(form_field) => {
                let (body_off, body_on) = annotation
                    .appearance
                    .dual()
                    .expect_internal("checkbox does not have dual appearance")
                    .at(span)?;
                let widget = form_field
                    .new_widget(annotation.bbox, body_off.normal, body_on.normal)
                    .with_off_rollover_appearance(body_off.hover)
                    .with_off_down_appearance(body_off.down)
                    .with_on_rollover_appearance(body_on.hover)
                    .with_on_down_appearance(body_on.down);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
            kf::FieldKind::Radio(form_field) => {
                let value = annotation
                    .value
                    .expect_internal("radio button has no value")
                    .at(span)?
                    .to_string();
                if value == "Off" {
                    bail!(
                        span, "PDF reserves the radio button value `\"Off\"`";
                        hint: "choose a different value or use `auto`";
                    );
                }
                // Selection is by label. Siblings can share an export value.
                let FieldAppearanceKind::Dual { active, body_off, body_on } =
                    annotation.appearance
                else {
                    return panic_internal("radio button does not have dual appearance")
                        .at(span);
                };
                let widget = form_field
                    .new_widget_with_selected(
                        annotation.bbox,
                        active,
                        value,
                        body_off.normal,
                        body_on.normal,
                    )
                    .with_off_rollover_appearance(body_off.hover)
                    .with_off_down_appearance(body_off.down)
                    .with_on_rollover_appearance(body_on.hover)
                    .with_on_down_appearance(body_on.down);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
            kf::FieldKind::Text(form_field) => {
                let body = annotation
                    .appearance
                    .single()
                    .expect_internal("textbox does not have single appearance")
                    .at(span)?;
                let widget = form_field.new_widget(annotation.bbox, body.normal);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
            kf::FieldKind::ListBox(form_field) => {
                let body = annotation
                    .appearance
                    .single()
                    .expect_internal("listbox does not have single appearance")
                    .at(span)?;
                let widget = form_field.new_widget(annotation.bbox, body.normal);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
            kf::FieldKind::ComboBox(form_field) => {
                let body = annotation
                    .appearance
                    .single()
                    .expect_internal("combobox does not have single appearance")
                    .at(span)?;
                let widget = form_field.new_widget(annotation.bbox, body.normal);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
            kf::FieldKind::Signature(form_field) => {
                let body = annotation
                    .appearance
                    .single()
                    .expect_internal("signature field does not have single appearance")
                    .at(span)?;
                let widget = form_field.new_widget(annotation.bbox, body.normal);

                insert_annotation(span, page, form_field, widget, action, describe)?
            }
        };

        Ok(identifier)
    }
}

fn insert_annotation<FT, A>(
    span: Span,
    page: &mut Page,
    form_field: &mut kf::FormField<FT>,
    mut widget: ka::WidgetAnnotation<A>,
    action: Option<Action>,
    describe: bool,
) -> SourceResult<Identifier>
where
    ka::WidgetAnnotation<A>: Into<ka::WidgetAnnotationKind>,
{
    // A widget with additional actions needs its own description in PDF/UA-2.
    if describe {
        let Some(label) = form_field.alt_name().filter(|s| !s.trim().is_empty()) else {
            bail!(span, "a PDF/UA-2 form widget needs a description";
                hint: "associate a non-empty form label with this field");
        };
        widget = widget.with_contents(label.to_owned());
    }
    widget.set_action_mouse_press(action);

    let annotation = ka::Annotation::from(widget).with_location(Some(span.into_raw()));
    Ok(page.add_widget_annotation(form_field, annotation))
}

/// A widget annotation containing appearance streams.
#[derive(Debug)]
pub(crate) struct WidgetAnnotation {
    /// Supply an annotation description for PDF/UA-2.
    describe: bool,
    /// The annotation id of this annotation in the tag tree, if any.
    pub annotation_id: Option<AnnotationId>,
    /// The location of the field this widget belongs to.
    ///
    /// Multiple widgets can belong to the same field, (e.g., radio buttons).
    pub field_location: Location,
    /// The span of the element defining this widget.
    span: Span,
    /// The bounding box of this widget on the page.
    bbox: kg::Rect,
    /// The value of this annotation, if any. Used for radio buttons.
    value: Option<EcoString>,
    /// The appearance streams of this annotation.
    appearance: FieldAppearanceKind<Stream>,
    /// The action to perform when this widget is clicked, if any.
    action: Option<WidgetAction>,
}

impl WidgetAnnotation {
    /// Converts the [`WidgetAction`] of this annotation to a krilla [`Action`].
    ///
    /// When converting, the appropriate field filters are applied to ensure the
    /// action only targets the fields in the same form as this widget.
    pub fn get_krilla_action(
        &self,
        gc: &mut GlobalContext,
    ) -> SourceResult<Option<Action>> {
        let get_fields = |form_location| -> SourceResult<Vec<String>> {
            Ok(gc
                .acro_form
                .get_field_iter_of_form(form_location)
                .expect_internal("cannot find form with given location")
                .at(self.span)?
                .filter(|field| {
                    !matches!(field.krilla_field, kf::FieldKind::PushButton(_))
                })
                .map(|field| field.name.to_string())
                .collect())
        };
        self.action
            .as_ref()
            .map(|action| match action {
                WidgetAction::Submit { form, target } => {
                    let fields = get_fields(*form)?;

                    if target.v.method == HttpMethod::Get {
                        bail!(
                            target.span,
                            "method `\"get\"` is not supported in PDF export"
                        )
                    }

                    let content_type = target.v.content_type.unwrap_or(ContentType::Fdf);
                    let format = match content_type {
                        ContentType::Fdf => SubmissionFormat::Fdf,
                        ContentType::UrlEncoded => {
                            SubmissionFormat::UrlEncoded(krilla::action::HttpMethod::Post)
                        }
                        ContentType::Xfdf => SubmissionFormat::Xfdf,
                        ContentType::Pdf => SubmissionFormat::Pdf,
                        ContentType::Multipart | ContentType::Plain => {
                            bail!(
                                target.span,
                                "content-type `{}` is not supported in PDF export",
                                content_type.into_value().repr()
                            )
                        }
                    };

                    if matches!(
                        content_type,
                        ContentType::UrlEncoded | ContentType::Xfdf | ContentType::Pdf
                    ) {
                        gc.warnings.push(warning!(
                            target.span,
                            "content-type `{}` has poor support among PDF readers", content_type.into_value().repr();
                            hint: "prefer the `\"fdf\"` content-type whenever possible"
                        ));
                    }

                    Ok(SubmitFormAction::new(target.v.url.to_string())
                        .with_fields(ActionFieldFilter::Include(fields))
                        .with_format(format)
                        .into())
                }
                WidgetAction::Reset { form } => {
                    let fields = get_fields(*form)?;
                    Ok(ResetFormAction::new(ActionFieldFilter::Include(fields)).into())
                }
            })
            .transpose()
    }

    /// Resolve the editing font independently of the glyphs in the initial appearance.
    pub fn editing_appearance(
        &self,
        gc: &mut GlobalContext,
    ) -> SourceResult<Option<VariableAppearance>> {
        let Some(text) = self.appearance.variable_text() else { return Ok(None) };
        editing_appearance(gc, text, self.span).map(Some)
    }

    fn get_krilla_text_alignment(&self) -> Option<TextAlignment> {
        self.appearance.variable_text().map(text_alignment)
    }
}

fn text_alignment(text: &VariableText) -> TextAlignment {
    match text.alignment {
        FixedAlignment::Start => TextAlignment::Left,
        FixedAlignment::Center => TextAlignment::Center,
        FixedAlignment::End => TextAlignment::Right,
    }
}

fn editing_appearance(
    gc: &mut GlobalContext,
    text: &VariableText,
    span: Span,
) -> SourceResult<VariableAppearance> {
    let (color, opacity) = match &text.fill_color {
        Paint::Solid(color) => crate::paint::convert_solid(color),
        _ => bail!(
            span, "text of a form field can only be filled with a solid color";
            hint: "remove the gradient or pattern"
        ),
    };
    let font = if gc.options.version() == PdfVersion::Pdf20 {
        let Some(font) = &text.font else {
            bail!(
                span, "no font available for PDF 2.0 form editing";
                hint: "choose a supported font that permits editable embedding";
            );
        };
        let font = crate::text::convert_font(gc, font.clone())?;
        gc.form_font_spans.entry(font.clone()).or_insert(span);
        FormFont::Embedded(font)
    } else {
        FormFont::Standard(get_standard_font(
            text.font_type,
            text.font_bold,
            text.font_italic,
        ))
    };
    Ok(VariableAppearance {
        font,
        font_size: text.font_size.to_pt_f32(),
        paint: Some(color.into()),
        opacity: NormalizedF32::new(opacity as f32 / 255.0).unwrap(),
    })
}

pub(crate) fn handle_field_widget(
    gc: &mut GlobalContext,
    fc: &mut FrameContext,
    surface: &mut Surface,
    widget: &FieldWidget,
) -> SourceResult<()> {
    let annot_bbox = bounding_box(fc, widget.size);

    fc.push();
    // Translate the entire frame so that the annotation's (0, 0) is the
    // frame's (0, 0). This allows de-duplicating the various widgets (XObject).
    let translate = Transform::translate(-annot_bbox.min.x, -annot_bbox.min.y);
    fc.state_mut().post_concat(translate);
    fc.state_mut().container_post_concat(translate);

    let is_variable_text = widget.appearance.variable_text().is_some();
    if is_variable_text && !fc.state().transform().is_only_translate() {
        bail!(
            widget.span, "textboxes and choice fields cannot be scaled, skewed, or rotated when exporting to PDF";
            hint: "remove any surrounding `scale`, `skew`, or `rotate` elements"
        )
    }

    let annot_bbox = annot_bbox.to_krilla().unwrap();
    // We want the stream bbox to be anchored at (0, 0), so it can be
    // de-duplicated among widgets.
    let stream_bbox =
        kg::Rect::from_xywh(0.0, 0.0, annot_bbox.width(), annot_bbox.height()).unwrap();

    let annotation_id = if tags::disabled(gc) {
        if let Some(outer_span) = gc.tags.in_widget {
            bail!(
                widget.span, "form fields cannot be placed inside other form fields";
                hint[outer_span]: "the outer form field is here";
            );
        }
        if gc.tags.in_tiling
            && let Some(accessibility) = gc.options.validators().accessibility()
        {
            let validator = accessibility.as_str();
            bail!(
                widget.span,
                "{validator} error: PDF artifacts may not contain form fields";
                hint: "a form field was used within a tiling";
            );
        }

        None
    } else {
        let (group_id, field_span) = gc
            .tags
            .tree
            .parent_form_field()
            .expect_internal("expected form field ancestor in logical tree")
            .at(widget.span)?;

        if gc.tags.tree.parent_artifact().is_some() {
            if let Some(accessibility) = gc.options.validators().accessibility() {
                let validator = accessibility.as_str();
                bail!(
                    field_span,
                    "{validator} error: PDF artifacts may not contain form fields";
                );
            }

            None
        } else {
            let annot_id = gc.tags.annotations.reserve();
            let group = gc.tags.tree.groups.get_mut(group_id);
            group.push_annotation(annot_id);
            Some(annot_id)
        }
    };

    gc.tags.in_widget = Some(widget.span);
    let appearance = widget.appearance.try_map(|frame| {
        create_field_stream(gc, fc, surface, frame, is_variable_text, stream_bbox)
    })?;
    gc.tags.in_widget = None;

    let annotation = WidgetAnnotation {
        describe: gc.options.validators().accessibility() == Some(Accessibility::UA2),
        annotation_id,
        span: widget.span,
        field_location: widget.field_location,
        bbox: annot_bbox,
        value: widget.value.clone(),
        appearance,
        action: widget.action.clone(),
    };

    fc.pop();
    fc.push_widget_annotation(annotation);

    Ok(())
}

/// Create a krilla [`Stream`] from a [`Frame`].
fn create_field_stream(
    gc: &mut GlobalContext,
    fc: &mut FrameContext,
    surface: &mut Surface,
    frame: &Frame,
    is_variable_text: bool,
    bbox: kg::Rect,
) -> SourceResult<Stream> {
    let mut builder = surface.stream_builder();
    let mut surface = builder.surface_with_bbox(bbox);

    if is_variable_text {
        surface.start_variable_text();
    }

    handle_frame(gc, fc, &mut surface, frame, Sides::splat(Abs::zero()), None)?;

    if is_variable_text {
        surface.end_variable_text();
    }

    surface.finish();
    Ok(builder.finish())
}

/// Get the appropriate standard font based on font type (sans, serif or mono),
/// bold, and italic.
fn get_standard_font(
    font_type: FontType,
    is_bold: bool,
    is_italic: bool,
) -> StandardFont {
    match (font_type, is_bold, is_italic) {
        (FontType::Sans, false, false) => StandardFont::Helvetica,
        (FontType::Sans, false, true) => StandardFont::HelveticaOblique,
        (FontType::Sans, true, false) => StandardFont::HelveticaBold,
        (FontType::Sans, true, true) => StandardFont::HelveticaBoldOblique,
        (FontType::Serif, false, false) => StandardFont::TimesRoman,
        (FontType::Serif, false, true) => StandardFont::TimesItalic,
        (FontType::Serif, true, false) => StandardFont::TimesBold,
        (FontType::Serif, true, true) => StandardFont::TimesBoldItalic,
        (FontType::Mono, false, false) => StandardFont::Courier,
        (FontType::Mono, false, true) => StandardFont::CourierOblique,
        (FontType::Mono, true, false) => StandardFont::CourierBold,
        (FontType::Mono, true, true) => StandardFont::CourierBoldOblique,
    }
}

type FieldGroup = IndexMap<EcoString, Node, FxBuildHasher>;

// Allow unbalanced enum under the assumption there are way more Leafs than
// Groups under normal use.
#[allow(clippy::large_enum_variant)]
enum Node {
    Group(FieldGroup),
    Leaf(Field),
}

impl Node {
    fn get_first_leaf(&self) -> Option<&Field> {
        match self {
            Self::Group(fields) => fields.values().find_map(Self::get_first_leaf),
            Self::Leaf(field) => Some(field),
        }
    }
}

/// Build the AcroForm's tree structure for the fields present in the document.
/// The flat field list is converted into a tree structure by splitting the
/// field names by the period character (`.`), as required by PDF.
pub(crate) fn build_field_tree(gc: &mut GlobalContext) -> SourceResult<kf::FieldTree> {
    fn insert_into_tree(
        fields: &mut FieldGroup,
        path: &str,
        field: Field,
    ) -> SourceResult<()> {
        let span = field.span;
        if let Some((path_segment, remainder)) = path.split_once('.') {
            let node = fields
                .entry(path_segment.into())
                .or_insert_with(|| Node::Group(FieldGroup::default()));
            match node {
                Node::Group(group) => {
                    insert_into_tree(group, remainder, field)?;
                }
                Node::Leaf(shorter_field) => {
                    let shorter_path = shorter_field.name.repr();
                    let longer_path = field.name.repr();
                    bail!(
                        shorter_field.span,
                        "form field name `{shorter_path}` conflicts with `{longer_path}`";
                        hint: "change the names so that `{shorter_path}` isn't fully contained by `{longer_path}`";
                        hint: "form fields use dot-separated paths to define nested fields";
                        hint[span]: "the field `{longer_path}` is here";
                    )
                }
            }
        } else {
            let name = field.name.repr();
            if let Some(conflicting_node) = fields.insert(path.into(), Node::Leaf(field))
            {
                match &conflicting_node {
                    Node::Group(_) => {
                        let longer_field = conflicting_node.get_first_leaf().unwrap();
                        let longer_path = longer_field.name.repr();
                        bail!(
                            span,
                            "form field name `{name}` conflicts with `{longer_path}`";
                            hint: "change the names so that `{name}` isn't fully contained by `{longer_path}`";
                            hint: "form fields use dot-separated paths to define nested fields";
                            hint[longer_field.span]: "the field `{longer_path}` is here";
                        )
                    }
                    Node::Leaf(conflicting_field) => {
                        bail!(
                            span, "two distinct form fields are named `{name}`";
                            hint: "change the name of one of the fields";
                            hint[conflicting_field.span]: "the other field is here";
                        )
                    }
                }
            }
        }

        Ok(())
    }

    fn to_krilla_tree(group: FieldGroup) -> Vec<kf::Node> {
        group
            .into_iter()
            .map(|(name, node)| match node {
                Node::Group(group) => {
                    let fields = to_krilla_tree(group);
                    let mut group = kf::FieldGroup::new(name.to_string());
                    group.fields = fields;
                    kf::Node::Group(group)
                }
                Node::Leaf(field) => kf::Node::Leaf(field.krilla_field),
            })
            .collect()
    }

    // A calculation or submit action can still depend on a field whose page
    // is omitted. Preserve its editing font without exporting the omitted
    // widget. A shared field always prefers the first *exported* placement.
    fn collect_omitted<'a>(
        frame: &'a Frame,
        placements: &HashMap<Location, Location>,
        styles: &mut HashMap<Location, (&'a VariableText, Span)>,
    ) {
        for (_, item) in frame.items() {
            match item {
                FrameItem::Group(group) => {
                    collect_omitted(&group.frame, placements, styles)
                }
                FrameItem::FormField(widget) => {
                    if let Some(text) = widget.appearance.variable_text() {
                        let loc = &widget.field_location;
                        styles
                            .entry(*placements.get(loc).unwrap_or(loc))
                            .or_insert((text, widget.span));
                    }
                }
                _ => {}
            }
        }
    }

    let mut omitted = HashMap::new();
    for (i, page) in gc.document.pages().iter().enumerate() {
        if gc.page_index_converter.pdf_page_index(i).is_none() {
            collect_omitted(&page.frame, &gc.acro_form.placements, &mut omitted);
        }
    }

    let mut fields = FieldGroup::default();
    for (location, mut field) in std::mem::take(&mut gc.acro_form.fields) {
        if !field.has_editing_style
            && let Some(&(text, span)) = omitted.get(&location)
        {
            let mut ap = editing_appearance(gc, text, span)?;
            if field.auto_size {
                ap.font_size = 0.0;
            }
            field.set_editing_style(ap, text_alignment(text));
        }
        let name = field.name.clone();
        insert_into_tree(&mut fields, &name, field)?;
    }

    Ok(kf::FieldTree { fields: to_krilla_tree(fields) })
}

/// A shared dropdown has only one /DA and /Q, even when its widgets have
/// different dimensions and independent normal appearance streams.
#[derive(Debug)]
struct DropdownStyle {
    appearance: VariableAppearance,
    alignment: TextAlignment,
    span: Span,
}

impl DropdownStyle {
    /// Compare the actual PDF editing settings. Two different source fonts
    /// can resolve to the same standard font in PDF 1.x.
    fn difference(
        &self,
        ap: &VariableAppearance,
        alignment: TextAlignment,
    ) -> Option<&'static str> {
        let same_font = match (&self.appearance.font, &ap.font) {
            (FormFont::Standard(a), FormFont::Standard(b)) => a == b,
            (FormFont::Embedded(a), FormFont::Embedded(b)) => a == b,
            _ => false,
        };
        if !same_font {
            Some("font")
        } else if self.appearance.font_size != ap.font_size {
            Some("font size")
        } else if self.appearance.paint != ap.paint {
            Some("text color")
        } else if self.appearance.opacity != ap.opacity {
            Some("text opacity")
        } else if self.alignment != alignment {
            Some("horizontal alignment")
        } else {
            None
        }
    }
}

#[derive(Debug, Default)]
pub(crate) struct AcroForm {
    /// Interactive form fields.
    fields: IndexMap<Location, Field, FxBuildHasher>,
    /// Each shared dropdown placement resolves to its first field.
    placements: HashMap<Location, Location>,
    /// Editing style of the first exported widget, keyed by field location.
    shared_styles: HashMap<Location, DropdownStyle>,
    /// Mapping from a form's location to the index range in the `fields` index
    /// map.
    form_to_fields: HashMap<Location, (usize, usize)>,
}

impl AcroForm {
    /// Preserve source order for ties, before grouping hierarchical field names.
    pub(crate) fn calculation_order(&self) -> Vec<String> {
        let mut entries: Vec<_> = self
            .fields
            .values()
            .filter_map(|field| Some((field.calculation_order?, field.name.to_string())))
            .collect();
        entries.sort_by_key(|(order, _)| *order);
        entries.into_iter().map(|(_, name)| name).collect()
    }

    pub(crate) fn collect_from_document(
        document: &PagedDocument,
        pages: &PageIndexConverter,
    ) -> SourceResult<Self> {
        let introspector = document.introspector();
        let mut acro_form = AcroForm::default();

        let forms = introspector.query(&FormElem::ELEM.select());
        for form in forms {
            let form_location = form.location().unwrap();
            let fields = introspector
                .query(&form_fields_selector().clone().within(form_location.into()));

            let index_start = acro_form.fields.len();

            let mut shared = HashMap::new();
            for field in fields {
                let id = acro_form.fields.len();
                let location = field.location().unwrap();
                let styles = StyleChain::default();
                if let Some(choice) = field.to_packed::<FormChoice>()
                    && choice.pdf_shared.get(styles)
                {
                    let Smart::Custom(name) = choice.name.get_cloned(styles) else {
                        bail!(field.span(), "pdf-shared requires an explicit name");
                    };
                    if choice.multiple.get(styles) {
                        bail!(field.span(), "pdf-shared requires a dropdown");
                    }
                    let settings = (
                        (
                            choice.options.get_cloned(styles),
                            choice.pdf_sort_locale.get_cloned(styles),
                        ),
                        choice.value.get_cloned(styles),
                        choice.pdf_editable.get(styles),
                        choice.disabled.get(styles),
                        choice.required.get(styles),
                        choice.pdf_auto_size.get(styles),
                        choice.pdf_spellcheck.get(styles),
                        choice.pdf_keystroke.get_cloned(styles),
                        choice.pdf_validate.get_cloned(styles),
                        choice.pdf_format.get_cloned(styles),
                        choice.pdf_calculate.get_cloned(styles),
                        choice.pdf_calculation_order.get(styles),
                    );
                    let (first, original, span) = shared
                        .entry(name.clone())
                        .or_insert_with(|| (location, settings.clone(), field.span()));
                    acro_form.placements.insert(location, *first);
                    if *first != location {
                        if *original != settings {
                            bail!(
                                field.span(), "inconsistent shared dropdown `{name}`";
                                hint[*span]: "the first placement is here";
                            );
                        }
                        continue;
                    }
                }
                let name_generator = || gen_field_name(id as u64 + 1);
                let field = Field::new(document, pages, field, name_generator)?;

                acro_form.fields.insert(location, field);
            }

            // Store index of the first and last field (+1) to belong to this
            // form.
            acro_form
                .form_to_fields
                .insert(form_location, (index_start, acro_form.fields.len()));
        }
        Ok(acro_form)
    }

    pub(crate) fn insert_annotation(
        &mut self,
        page: &mut Page,
        annotation: WidgetAnnotation,
        action: Option<Action>,
        editing_appearance: Option<VariableAppearance>,
    ) -> SourceResult<Identifier> {
        let location = annotation.field_location;
        let shared = self.placements.get(&location);
        let field = self
            .fields
            .get_mut(shared.unwrap_or(&location))
            .expect_internal("could not find field for location")
            .at(annotation.span)?;

        let mut editing_appearance = editing_appearance;
        if field.auto_size
            && let Some(ap) = &mut editing_appearance
        {
            ap.font_size = 0.0;
        }

        if let Some(&first) = shared
            && let Some(ap) = &editing_appearance
            && let Some(alignment) = annotation.get_krilla_text_alignment()
        {
            let style =
                self.shared_styles.entry(first).or_insert_with(|| DropdownStyle {
                    appearance: ap.clone(),
                    alignment,
                    span: annotation.span,
                });
            if let Some(property) = style.difference(ap, alignment) {
                bail!(
                    annotation.span, "inconsistent {property} for shared dropdown `{}`", field.name;
                    hint[style.span]: "the first exported widget is here";
                    hint: "use the same {property} for all placements of this field";
                );
            }
        }
        field.insert_annotation(page, annotation, action, editing_appearance)
    }

    pub(crate) fn get_field_iter_of_form(
        &self,
        form_location: Location,
    ) -> Option<impl Iterator<Item = &Field>> {
        let (from, to) = *self.form_to_fields.get(&form_location)?;
        Some(self.fields.as_slice()[from..to].values())
    }

    pub(crate) fn is_empty(&self) -> bool {
        self.fields.is_empty()
    }
}
