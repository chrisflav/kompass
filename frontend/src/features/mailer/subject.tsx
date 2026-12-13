/** Mirrors SUBJECT_MAX_LENGTH in mailer/models.py (messages and templates). */
export const SUBJECT_MAX_LENGTH = 255;

/** Characters as the API counts them: an emoji is one, not two UTF-16 units. */
export function subjectLength(subject: string): number {
  return [...subject].length;
}

export function subjectTooLong(subject: string): boolean {
  return subjectLength(subject) > SUBJECT_MAX_LENGTH;
}

/**
 * The subject's length against its limit, under the input. Past the limit it
 * turns into an error rather than the input refusing to take more, so a pasted
 * or rendered subject is never cut off unseen.
 */
export function SubjectCounter({ subject }: { subject: string }) {
  const length = subjectLength(subject);
  if (length > SUBJECT_MAX_LENGTH)
    return (
      <span className="field-error">
        {`${length - SUBJECT_MAX_LENGTH} Zeichen zu viel: Der Betreff darf höchstens ${SUBJECT_MAX_LENGTH} Zeichen lang sein.`}
      </span>
    );
  return <span className="field-hint">{`${length}/${SUBJECT_MAX_LENGTH} Zeichen`}</span>;
}
