import 'package:flutter/material.dart';

class SessionCategoryField extends StatelessWidget {
  const SessionCategoryField({
    super.key,
    required this.names,
    required this.onChanged,
    this.initialName,
  });
  final String? initialName;
  final Iterable<String> names;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) => Autocomplete<String>(
    initialValue: TextEditingValue(text: initialName ?? ''),
    optionsBuilder: (value) => names.where(
      (name) => name.toLowerCase().contains(value.text.trim().toLowerCase()),
    ),
    onSelected: onChanged,
    fieldViewBuilder: (_, controller, focus, submit) => TextField(
      controller: controller,
      focusNode: focus,
      onChanged: onChanged,
      maxLength: 120,
      onSubmitted: (_) => submit(),
      decoration: const InputDecoration(
        labelText: 'Kategori',
        helperText: 'Välj en egen kategori eller skriv ett nytt namn.',
      ),
    ),
  );
}
