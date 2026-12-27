/// Item condition enum
enum Condition {
  clean,
  dirty,
  laundry,
  repair,
  donate;

  String get value => name;

  static Condition fromString(String value) {
    return Condition.values.firstWhere(
      (e) => e.value == value,
      orElse: () => Condition.clean,
    );
  }

}
