import http from 'k6/http';
import { check } from 'k6';

function positiveInteger(name, fallback) {
  const value = Number(__ENV[name] ?? fallback);
  if (!Number.isSafeInteger(value) || value < 1) {
    throw new Error(`${name} must be a positive integer`);
  }
  return value;
}

const baseUrl = (__ENV.BASE_URL || 'http://traefik.traefik.svc.cluster.local').replace(/\/+$/, '');
const host = __ENV.APP_HOST || 'app.local';
const rps = positiveInteger('RPS', 5);
const preAllocatedVUs = positiveInteger('PRE_ALLOCATED_VUS', rps);
const maxVUs = positiveInteger('MAX_VUS', preAllocatedVUs * 5);
if (maxVUs < preAllocatedVUs) {
  throw new Error('MAX_VUS must be at least PRE_ALLOCATED_VUS');
}

export const options = {
  scenarios: {
    parcelpost: {
      executor: 'constant-arrival-rate',
      rate: rps,
      timeUnit: '1s',
      duration: __ENV.DURATION || '10m',
      preAllocatedVUs,
      maxVUs,
    },
  },
  thresholds: {
    'checks{scenario:parcelpost}': ['rate>=0.99'],
    dropped_iterations: ['count==0'],
  },
  systemTags: ['name', 'method', 'status', 'scenario', 'expected_response'],
};

const nextStatus = {
  created: 'picked_up',
  picked_up: 'in_transit',
  in_transit: 'out_for_delivery',
  out_for_delivery: 'delivered',
};

// Each VU updates only shipments it created, so other VUs cannot race its transitions.
const shipments = [];
const shipmentLimit = 32;

function request(method, path, name, expectedStatus, payload = null) {
  const headers = { Host: host };
  if (payload !== null) {
    headers['Content-Type'] = 'application/json';
  }
  const response = http.request(method, baseUrl + path, payload === null ? null : JSON.stringify(payload), {
    headers,
    tags: { name },
    redirects: 0,
    timeout: '5s',
  });
  check(response, { [`${name} returns ${expectedStatus}`]: (result) => result.status === expectedStatus });
  return response;
}

export function setup() {
  if (request('GET', '/readyz', 'GET /readyz', 200).status !== 200) {
    throw new Error('ParcelPost is not ready through the configured ingress');
  }
  const metrics = request('GET', '/metrics', 'GET /metrics', 200);
  if (metrics.status !== 200 || !metrics.body.includes('parcelpost_build_info')) {
    throw new Error('The configured ingress did not return ParcelPost metrics');
  }
}

function createShipment() {
  const response = request('POST', '/shipments', 'POST /shipments', 201, {
    origin: 'San Jose',
    destination: 'Oakland',
  });
  if (response.status === 201) {
    const shipment = response.json();
    shipments.push({ id: shipment.id, status: shipment.status });
    if (shipments.length > shipmentLimit) {
      shipments.shift();
    }
  }
}

function listShipments() {
  request('GET', '/shipments', 'GET /shipments', 200);
}

export default function () {
  const choice = Math.random();
  if (choice < 0.50) {
    listShipments();
  } else if (choice < 0.70) {
    const shipment = shipments[Math.floor(Math.random() * shipments.length)];
    if (shipment) {
      request('GET', `/shipments/${shipment.id}`, 'GET /shipments/{id}', 200);
    } else {
      listShipments();
    }
  } else if (choice < 0.82) {
    createShipment();
  } else if (choice < 0.94) {
    const shipment = shipments.find((candidate) => nextStatus[candidate.status]);
    if (!shipment) {
      createShipment();
      return;
    }
    const status = nextStatus[shipment.status];
    const response = request('PATCH', `/shipments/${shipment.id}/status`, 'PATCH /shipments/{id}/status', 200, { status });
    if (response.status === 200) {
      shipment.status = status;
    } else if (response.status === 404 || response.status === 409 || response.status === 0 || response.status >= 500) {
      // A timeout or server error can leave the write outcome unknown. Retire the ID.
      shipments.splice(shipments.indexOf(shipment), 1);
    }
  } else {
    const path = choice < 0.96 ? '/healthz' : choice < 0.98 ? '/readyz' : '/version';
    request('GET', path, `GET ${path}`, 200);
  }
}
