/** Fork settings' values in one layer of settings.json ("fork": {...}); a missing key follows the level above. */
export interface ForkValues {
  /** empty follows the person's language */
  language?: string
  slug_max?: number
  fix_rounds?: number
}

/** Settings › Fork: the defaults, Everywhere's own, and each space's and repo's own values (Config.repos keys). */
export interface ForkConfig {
  defaults: Required<ForkValues>
  all: ForkValues
  spaces: Record<string, ForkValues>
  repos: Record<string, ForkValues>
}
