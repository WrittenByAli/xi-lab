import { Link, useLocation } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import PageHeader from '../components/ui/PageHeader'
import { buttonClasses } from '../components/ui/Button'

/** Catch-all for unknown paths; before it existed they rendered an empty page. */
export default function NotFound() {
  const { pathname } = useLocation()
  return (
    <div>
      <PageHeader
        index="404"
        kicker="Off the field"
        title="Page not found."
        description={
          <>
            There is nothing at <code className="stat text-[13px] text-ink">{pathname}</code>. The address may be mistyped or the page may have moved.
          </>
        }
      />
      <Link to="/" className={buttonClasses('primary', 'lg')}>
        Back to the overview <ArrowRight className="h-4 w-4" />
      </Link>
    </div>
  )
}
