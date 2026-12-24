#show regex("\\d{4}-\\d{2}-\\d{2}"): it => {
  let (y, m, d) = it.text.split("-")
  let months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
  [#d #months.at(int(m) - 1) #y]
}

= Release schedule

// BEGIN GENERATED -- do not edit
The code freeze starts on 2026-03-14 and the release is on 2026-04-02.
A follow-up patch is planned for 2026-04-30.
// END GENERATED -- do not edit

= Notes

Dates are stored in ISO format in the source.
