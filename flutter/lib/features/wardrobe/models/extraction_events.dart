/// The studio photo carried by an extraction payload, for the batch and the
/// single-photo flow alike: the stored URL when there is one, else the inline
/// bytes as a data URI, else null.
///
/// URL first because the backend sends both on a live event, a URL saves with
/// one server-side copy instead of a multi-MB re-upload, and a replayed event
/// has its inline bytes stripped.
String? generatedImageSource(Map<String, dynamic> json) {
  final url = json['generated_image_url']?.toString();
  if (url != null && url.isNotEmpty) return url;
  final base64 = json['generated_image_base64']?.toString();
  if (base64 != null && base64.isNotEmpty) {
    return 'data:image/png;base64,$base64';
  }
  return null;
}

/// Folds the pieces of one payload into the review list by id, so an event
/// the stream replays cannot add a piece twice.
///
/// A piece in both lists becomes `merge(current, incoming)`. A partial
/// payload (one photo, one piece) keeps the other pieces and appends new
/// ones. A [complete] payload is the server's whole list: its pieces and its
/// order win. Two pieces that share an id inside one payload (the backend
/// omitted it) both stay.
List<T> mergeById<T>(
  List<T> current,
  List<T> incoming, {
  required String Function(T) idOf,
  required T Function(T current, T incoming) merge,
  bool complete = false,
}) {
  final known = {for (final piece in current) idOf(piece): piece};
  if (complete) {
    return [
      for (final piece in incoming)
        if (known[idOf(piece)] case final T old?) merge(old, piece) else piece,
    ];
  }
  final updates = {for (final piece in incoming) idOf(piece): piece};
  return [
    for (final piece in current)
      if (updates[idOf(piece)] case final T update?)
        merge(piece, update)
      else
        piece,
    for (final piece in incoming)
      if (!known.containsKey(idOf(piece))) piece,
  ];
}
