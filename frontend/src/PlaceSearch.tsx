import { useEffect, useRef, useState, type FormEvent } from 'react'
import { MapPin, Search } from 'lucide-react'
import { t } from './language'
import { ScreenPopover } from './popups'

export type MapPlace = {
  name: string
  address: string
  point: [number, number]
  bounds?: [[number, number], [number, number]]
  zoom: number
}

type PhotonFeature = {
  geometry?: { type?: string; coordinates?: number[] }
  properties?: {
    name?: string; street?: string; housenumber?: string; locality?: string; district?: string
    city?: string; county?: string; state?: string; country?: string; postcode?: string
    osm_value?: string; type?: string; extent?: number[]
  }
}

const zoomByType: Record<string, number> = { country: 5, state: 8, county: 11, city: 13, town: 14, village: 15 }
const notices = {
  loading: 'Searching for places…',
  empty: 'No places found. Try adding a district or state.',
  unavailable: 'Place search is unavailable. Try again or enter latitude, longitude.',
  invalid: 'Enter a valid latitude and longitude.',
}
type SearchState = { status: 'idle' | keyof typeof notices } | { status: 'results'; places: MapPlace[] }

function validPoint(latitude: number, longitude: number) {
  return Number.isFinite(latitude) && Number.isFinite(longitude) && Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180
}

function result(feature: PhotonFeature): MapPlace | null {
  const properties = feature?.properties
  const geometry = feature?.geometry
  if (!properties || geometry?.type !== 'Point' || !Array.isArray(geometry.coordinates)) return null
  const [longitude, latitude] = geometry.coordinates
  if (!validPoint(latitude, longitude)) return null
  const street = [properties.street, properties.housenumber].filter(Boolean).join(' ')
  const location = [properties.name, street, properties.locality, properties.district, properties.city,
    properties.county, properties.state, properties.postcode, properties.country]
  const [name, ...details] = new Set(location.flatMap(part => typeof part === 'string' && part.trim() ? [part.trim()] : []))
  if (!name) return null

  const [west, north, east, south] = Array.isArray(properties.extent) ? properties.extent : []
  const bounds: MapPlace['bounds'] = validPoint(south, west) && validPoint(north, east) && south < north && west < east
    ? [[south, west], [north, east]] : undefined
  return { name, address: details.join(', '), point: [latitude, longitude], bounds,
    zoom: zoomByType[properties.osm_value || ''] ?? zoomByType[properties.type || ''] ?? 17 }
}

export default function PlaceSearch({ onSelect }: { onSelect: (place: MapPlace) => void }) {
  const [query, setQuery] = useState('')
  const [state, setState] = useState<SearchState>({ status: 'idle' })
  const request = useRef<AbortController | null>(null)
  const cache = useRef(new Map<string, MapPlace[]>())
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => () => request.current?.abort(), [])

  function dismiss() {
    request.current?.abort()
    setState({ status: 'idle' })
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const term = query.trim().replace(/\s+/g, ' ')
    if (term.length < 2 || state.status === 'loading') return
    const coordinates = term.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))$/)
    if (coordinates) {
      const latitude = Number(coordinates[1])
      const longitude = Number(coordinates[2])
      if (!validPoint(latitude, longitude)) {
        setState({ status: 'invalid' })
        return
      }
      onSelect({ name: `${latitude}, ${longitude}`, address: '', point: [latitude, longitude], zoom: 17 })
      setState({ status: 'idle' })
      return
    }

    const key = term.toLowerCase()
    const cached = cache.current.get(key)
    if (cached) {
      setState(cached.length ? { status: 'results', places: cached } : { status: 'empty' })
      return
    }

    const controller = new AbortController()
    request.current = controller
    setState({ status: 'loading' })
    try {
      const url = new URL(import.meta.env.VITE_PLACE_SEARCH_URL || 'https://photon.komoot.io/api/')
      url.searchParams.set('q', term)
      url.searchParams.set('limit', '6')
      const response = await fetch(url, {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
      })
      if (!response.ok) throw new Error('Place lookup failed.')
      const data: { features?: PhotonFeature[] } | null = await response.json()
      if (!Array.isArray(data?.features)) throw new Error('Invalid place results.')
      const places = data.features.map(result).filter((place): place is MapPlace => place !== null)
      if (controller.signal.aborted) return
      if (cache.current.size >= 24) cache.current.clear()
      cache.current.set(key, places)
      setState(places.length ? { status: 'results', places } : { status: 'empty' })
    } catch {
      if (!controller.signal.aborted) setState({ status: 'unavailable' })
    } finally {
      if (request.current === controller) request.current = null
    }
  }

  return <div className="place-search" onKeyDown={event => {
    if (event.key === 'Escape') {
      event.stopPropagation()
      dismiss()
      input.current?.focus()
    }
  }}>
    <form className="place-search-form" onSubmit={search} aria-label={t('Place search')}>
      <input ref={input} type="search" autoComplete="off" maxLength={160} value={query}
        aria-label={t('Search for a place')} placeholder={t('Town, address or coordinates')}
        onChange={event => { dismiss(); setQuery(event.target.value) }}/>
      <button type="submit" className="button" disabled={query.trim().length < 2 || state.status === 'loading'}>
        <Search size={16} aria-hidden="true"/> {t('Search')}
      </button>
    </form>
    {state.status !== 'idle' && <ScreenPopover className="place-result-popover" onDismiss={dismiss}>
    {state.status === 'results' ? <ul className="place-results" aria-label={t('Place results')}>
      {state.places.map(place => <li key={JSON.stringify([place.name, place.address, place.point])}>
        <button type="button" onClick={() => { onSelect(place); dismiss(); input.current?.focus() }}>
          <MapPin size={17} aria-hidden="true"/>
          <span><strong>{place.name}</strong>{place.address && <small>{place.address}</small>}</span>
        </button>
      </li>)}
    </ul> : <p className="place-notice" role="status">{t(notices[state.status])}</p>}
    </ScreenPopover>}
  </div>
}
